"""Persist explicit processing snapshots inside the registered CT upload."""
from hashlib import sha256
from io import BytesIO
from math import isfinite
from numbers import Real
import re
from uuid import uuid4

from PIL import Image

from case_delete import upload_path
from permissions import REVIEW, VIEW
from workflow_store import IN_PROGRESS, WorkflowError, _read

METHODS = {
    '밝기 보정': 'brightness', 'CLAHE 대비 보정': 'clahe',
    '양방향 필터': 'bilateral', 'Canny 경계 검출': 'canny',
    '2D 연결 성분 분석': 'connected_components',
}
MAX_BYTES = 32 * 1024 * 1024


class ProcessingError(Exception):
    pass


def png_info(data):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ProcessingError('Invalid PNG size.')
    try:
        with Image.open(BytesIO(data), formats=['PNG']) as image:
            if image.width * image.height > 16_777_216:
                raise ProcessingError('Image dimensions too large.')
            size = image.size
            image.load()
            return size
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ProcessingError('Invalid PNG image.') from exc


def parameters_snapshot(parameters):
    if not isinstance(parameters, dict) or len(parameters) > 32:
        raise ProcessingError('Invalid processing parameters.')
    result = {}
    for key, value in parameters.items():
        if not isinstance(key, str) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]{0,63}', key):
            raise ProcessingError('Invalid parameter name.')
        if type(value) is bool:
            result[key] = value
        elif isinstance(value, Real) and isfinite(float(value)):
            result[key] = float(value)
        else:
            raise ProcessingError('Invalid parameter value.')
    return result


class ProcessingRepository:
    def __init__(self, workflow, storage):
        self.workflow, self.storage = workflow, storage

    def _folder(self, case_id, case, stored):
        if not stored or case.get('storage_backend') != 'jcloud_disk':
            raise ProcessingError('Only registered CT uploads are supported.')
        folder = upload_path(self.storage, case_id, case.get('image_ref'))
        if not folder.is_dir() or not any(p.is_file() and not p.is_symlink() for p in folder.glob('*.dcm')):
            raise ProcessingError('CT files are not on this server.')
        return folder

    def _image_path(self, folder, record_id, name):
        if not isinstance(record_id, str) or not re.fullmatch('[0-9a-f]{32}', record_id):
            raise ProcessingError('Invalid processing ID.')
        path = folder / 'processing' / record_id / name
        if path.resolve() != path:
            raise ProcessingError('Unsafe processing path.')
        return path

    def save(self, user, case_id, expected_ref, slice_number, series_uid, sop_uid,
             method, parameters, original_png, result_png):
        # Check authoritative permissions before writing any files.
        _, case, stored = self.workflow.require_case(user, case_id, REVIEW)
        folder = self._folder(case_id, case, stored)
        if case.get('review_status') != IN_PROGRESS or case.get('image_ref') != expected_ref:
            raise ProcessingError('Review is not in progress or case changed.')
        if (type(slice_number) is not int or not 1 <= slice_number <= case.get('slice_count', 0)
                or not series_uid or series_uid != case.get('series_uid')
                or not isinstance(sop_uid, str) or not sop_uid or len(sop_uid) > 64):
            raise ProcessingError('CT slice does not match the registered case.')
        if method not in METHODS:
            raise ProcessingError('Unsupported processing algorithm.')
        params = parameters_snapshot(parameters)
        if png_info(original_png) != png_info(result_png):
            raise ProcessingError('Original/result dimensions differ.')
        revision = case.get('review_revision', 0)
        record_id = uuid4().hex
        original_path = self._image_path(folder, record_id, 'original.png')
        result_path = self._image_path(folder, record_id, 'result.png')
        # Do not recreate a deleted upload directory. A unique child directory
        # ensures concurrent saves cannot overwrite another record.
        import shutil
        try:
            original_path.parent.parent.mkdir(exist_ok=True)
            original_path.parent.mkdir()
            original_path.write_bytes(original_png)
            result_path.write_bytes(result_png)
        except OSError:
            shutil.rmtree(original_path.parent, ignore_errors=True)
            raise
        prefix = f'{expected_ref}/processing/{record_id}'
        data = {
            'case_id': case_id, 'slice_number': slice_number, 'series_uid': series_uid,
            'sop_uid': sop_uid, 'source': 'dicom_display_png', 'algorithm': METHODS[method],
            'parameters': params, 'original_ref': prefix + '/original.png',
            'result_ref': prefix + '/result.png', 'original_sha256': sha256(original_png).hexdigest(),
            'result_sha256': sha256(result_png).hexdigest(), 'author_uid': user.uid,
            'author_email': user.email, 'created_at': self.workflow.timestamp,
            'review_revision': revision,
        }

        def operation(tx):
            ref, fresh, real = self.workflow.require_case(user, case_id, REVIEW, tx)
            if (not real or fresh.get('image_ref') != expected_ref
                    or fresh.get('review_status') != IN_PROGRESS
                    or fresh.get('review_revision', 0) != revision
                    or fresh.get('series_uid') != series_uid):
                raise ProcessingError('Case or review state changed.')
            if not original_path.is_file() or not result_path.is_file():
                raise ProcessingError('Processing files no longer exist.')
            tx.create(ref.collection('processing_history').document(record_id), data)
        try:
            self.workflow.transaction(operation)
        except (ProcessingError, WorkflowError):
            shutil.rmtree(original_path.parent, ignore_errors=True)
            raise
        # For unknown transaction/network failures retain files: commit may have
        # succeeded. Case deletion will remove any orphaned files as well.
        return record_id

    def history(self, user, case_id):
        ref, _, stored = self.workflow.require_case(user, case_id, VIEW)
        if not stored:
            return []
        rows = [dict(s.to_dict(), record_id=s.id) for s in
                ref.collection('processing_history').order_by('created_at').stream(timeout=10)]
        return rows[::-1]

    def images(self, user, case_id, record_id):
        ref, case, stored = self.workflow.require_case(user, case_id, VIEW)
        folder = self._folder(case_id, case, stored)
        original_path = self._image_path(folder, record_id, 'original.png')
        result_path = self._image_path(folder, record_id, 'result.png')
        data = _read(ref.collection('processing_history').document(record_id))
        if not data or data.get('case_id') != case_id:
            raise ProcessingError('Processing record not found.')
        images = []
        for name, path in [('original', original_path), ('result', result_path)]:
            if data.get(name + '_ref') != path.relative_to(self.storage.root).as_posix():
                raise ProcessingError('Invalid image reference.')
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                raise ProcessingError('Saved image unavailable on this server.')
            content = path.read_bytes()
            if sha256(content).hexdigest() != data.get(name + '_sha256'):
                raise ProcessingError('Saved image integrity check failed.')
            png_info(content)
            images.append(content)
        return tuple(images)
