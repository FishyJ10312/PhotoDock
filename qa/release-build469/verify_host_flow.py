"""Exercise the mounted candidate's HTTP workflow against a disposable library."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from PIL import Image

BASE = 'http://127.0.0.1:18773'
OUT = Path(__file__).parent/'native-run'


def get(path):
    with urlopen(BASE + path, timeout=5) as response:
        return response.read()


def wait_for(callback):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        result = callback()
        if result:
            return result
        time.sleep(.1)
    raise AssertionError('Operation did not complete')


def verify():
    html = get('/').decode()
    assert 'content="0.4.62-b7"' in html
    token = re.search(r'<meta name="photodock-token" content="([^"]+)"', html)[1]

    def post(path, body):
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = Request(BASE + path, data=payload,
                          headers={'X-PhotoDock-Token': token, 'Content-Type': 'application/json'})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def state():
        return json.loads(get('/api/state'))

    identity = json.loads(get('/api/desktop/status'))
    assert identity['version'] == '0.4.62' and not identity['status']['receiver_running']
    result = post('/api/folders/pick/status', json.loads((OUT/'picker-cancel.json').read_text()))
    assert result['status'] == 'cancelled'
    root = Path((OUT/'scratch-path.txt').read_text().strip())
    settings = (root/'data/settings.json').read_bytes()
    assert json.loads(settings)['nas'] == ''
    (OUT/'picker-cancel.json').write_text(json.dumps({'system_panel_cancelled': True, 'settings_unchanged': True}))
    assert state()['people_model'] is False

    fingerprints = {}
    for index in range(5):
        image = BytesIO()
        Image.new('RGB', (128, 96), (20 + 30*index, 80, 40)).save(image, 'PNG')
        name = f'RC-{index}.png'
        data = image.getvalue()
        fingerprints[name] = sha256(data).hexdigest()
        post('/api/import?name=' + name, data)

    photos = wait_for(lambda: state()['assets'] if state()['counts']['total'] == 5 else None)
    photos.sort(key=lambda a: a['name'])
    ids = [photo['id'] for photo in photos]
    rating = post('/api/review/rating', {'id': ids[0], 'rating': 4, 'revision': 0})
    assert rating['rating'] == 4
    key = uuid4().hex
    params = dict(mode='long', fusion='clean', format='png', feather=8, align=False,
                  protect=False, people=True, small_people=False, preserve_motion=False,
                  clean_region=True, shadow=False, detail=False)
    draft = dict(version=1, ids=ids, options=params, roi=[.1, .1, .8, .8],
                 brush=dict(enabled=False, frames=[], tracking=None, reviewed=[]))
    assert post('/api/drafts/create', {'id': key, 'name': 'Build 469 draft', 'draft': draft})['saved']
    restored = post('/api/drafts/get', {'id': key})
    assert restored['draft'] == draft
    try:
        post('/api/compose', dict(ids=ids, mode='long', fusion='clean', remove_people=True))
    except HTTPError as exc:
        assert exc.code == 400 and '未提供自动人像识别' in json.load(exc)['error']
    else:
        raise AssertionError('Expected explicit model-unavailable response')
    submitted = post('/api/compose', dict(ids=ids, mode='long', fusion='smooth', align=False, format='png'))
    job_id = submitted['id']
    job = wait_for(lambda: next((job for job in state()['jobs']
                                 if job['id'] == job_id and job['status'] in ('done', 'error')), None))
    assert job['status'] == 'done', job
    image = Image.open(BytesIO(get('/export/' + job_id + '?file=image')))
    assert image.format == 'PNG' and image.size == (128, 96)
    assert all(sha256(Path(photo['path']).read_bytes()).hexdigest() == fingerprints[photo['name']]
               for photo in photos)
    assert (root/'data/settings.json').read_bytes() == settings
    return dict(version=identity['version'], ui='B7', imported=5, rating=4,
                named_draft_restored=True, model_free_rejection=True,
                png_size=list(image.size), originals_sha_verified=True, settings_preserved=True)


if __name__ == '__main__':
    result = verify()
    with (OUT/'workflow.json').open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result))
