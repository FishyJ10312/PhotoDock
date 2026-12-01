"""HTTP test transport that never routes generated local requests to a proxy."""
import urllib.parse
import urllib.request

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def urlopen(request, **kwargs):
    url = request.full_url if isinstance(request, urllib.request.Request) else request
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('Local HTTP tests must target a loopback server')
    return _opener.open(request, **kwargs)
