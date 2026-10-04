"""Native equivalents of the inherited SAB/ARR/Plex application policy gates."""
import re
import xml.etree.ElementTree as ET
import urllib.parse

from policy import require


def sab_size(value):
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*(B|K|KB|M|MB|G|GB|T|TB)', value.strip(), re.I)
    require(match is not None, 'SABnzbd free-space guard format unsupported')
    unit = match[2].upper()[0]
    return float(match[1]) * 1024 ** {'B': 0, 'K': 1, 'M': 2, 'G': 3, 'T': 4}[unit]


def sab_offline_preflight(root, minimum_gib, protect):
    """Refuse unsafe restored provider/queue config before SABnzbd can run."""
    directory = root / 'config/sabnzbd'
    path = directory / 'sabnzbd.ini'
    if not path.exists():
        require(not any(directory.iterdir()), 'SABnzbd state without configuration cannot be bootstrapped safely')
        return  # Empty first-run wizard has no provider credentials or jobs.
    protect(path)
    text = path.read_text()
    misc = re.search(r'(?ms)^\[misc\]\s*\n(.*?)(?=^\[|\Z)', text)
    require(misc is not None, 'SABnzbd misc configuration missing')
    settings = dict(re.findall(r'(?m)^\s*([a-z_]+)\s*=\s*(.*?)\s*$', misc[1]))
    settings = {k: v.strip('"\'') for k, v in settings.items()}
    require(settings.get('download_dir') == '/data/downloads/incomplete'
            and settings.get('complete_dir') == '/data/downloads/complete'
            and sab_size(settings.get('download_free', '')) >= minimum_gib * 1024 ** 3
            and sab_size(settings.get('complete_free', '')) >= minimum_gib * 1024 ** 3,
            'SABnzbd offline download paths/storage guards must be configured before restart')
    servers = re.search(r'(?ms)^\[servers\]\s*\n(.*?)(?=^\[[^\[]|\Z)', text)
    require(servers is not None, 'SABnzbd provider configuration unavailable')
    entries = re.split(r'(?m)^\s*\[\[[^\]]+\]\]\s*$', servers[1])[1:]
    for entry in entries:
        values = dict(re.findall(r'(?m)^\s*([a-z_]+)\s*=\s*(.*?)\s*$', entry))
        if values.get('enable') == '1':
            require(values.get('ssl') == '1', 'SABnzbd enabled provider must use TLS before restart')


def sab_policy(root, minimum_gib, api_factory, protect):
    path = root / 'config/sabnzbd/sabnzbd.ini'
    protect(path)
    text = path.read_text()
    # ConfigObj uses nested server/category sections; parse only flat misc settings.
    misc = re.search(r'(?ms)^\[misc\]\s*\n(.*?)(?=^\[|\Z)', text)
    require(misc is not None, 'SABnzbd misc configuration missing')
    settings = {}
    for line in misc[1].splitlines():
        match = re.match(r'^\s*([a-z_]+)\s*=\s*(.*?)\s*$', line)
        if match:
            require(match[1] not in settings, 'Duplicate SABnzbd setting')
            settings[match[1]] = match[2].strip('"\'')
    require(settings.get('download_dir') == '/data/downloads/incomplete'
            and settings.get('complete_dir') == '/data/downloads/complete',
            'SABnzbd canonical paths missing')
    require(sab_size(settings.get('download_free', '')) >= minimum_gib * 1024 ** 3
            and sab_size(settings.get('complete_free', '')) >= minimum_gib * 1024 ** 3
            and settings.get('fulldisk_autoresume') == '1', 'SABnzbd storage guards missing')
    key = settings.get('api_key')
    require(key and re.fullmatch(r'[a-fA-F0-9]{32,64}', key), 'SABnzbd API key unavailable')
    api = api_factory('http://127.0.0.1:8081')
    queue = api.request('/api', {'output': 'json', 'mode': 'queue', 'apikey': key})
    categories = api.request('/api', {'output': 'json', 'mode': 'get_cats', 'apikey': key})
    require(isinstance(queue.get('queue', {}).get('paused'), bool), 'SABnzbd queue state unavailable')
    require({'radarr', 'sonarr', 'books'} <= set(categories.get('categories', [])),
            'SABnzbd required categories missing')
    # Provider TLS is independent of the torrent VPN. Prove live configuration,
    # rather than merely preserving a documentation instruction.
    servers = api.request('/api', {'output': 'json', 'mode': 'get_config', 'section': 'servers', 'apikey': key})
    configured = servers.get('config', {}).get('servers', {})
    entries = list(configured.values()) if isinstance(configured, dict) else configured
    require(isinstance(entries, list), 'SABnzbd server configuration unavailable')
    enabled = [server for server in entries if server.get('enable') in (1, True, '1')]
    require(enabled and all(server.get('ssl') in (1, True, '1') for server in enabled),
            'Every enabled Usenet provider must use TLS')


def quality_resolutions(items):
    require(isinstance(items, list), 'ARR quality items unavailable')
    result = []
    for item in items:
        if item.get('items'):
            result.extend(quality_resolutions(item['items']))
        elif item.get('allowed') is True and item.get('quality') is not None:
            resolution = item['quality'].get('resolution')
            require(type(resolution) is int, 'ARR quality resolution unknown')
            result.append(resolution)
    return result


def validate_arr(api, service, category, library_path):
    indexers = api.request('/api/v3/indexer')
    media = api.request('/api/v3/config/mediamanagement')
    downloads = api.request('/api/v3/config/downloadclient')
    clients = api.request('/api/v3/downloadclient')
    profiles = api.request('/api/v3/qualityprofile')
    library = api.request('/api/v3/' + ('movie' if service == 'radarr' else 'series'))
    require(isinstance(indexers, list) and any(all(i.get(k) is True for k in
            ('enableRss', 'enableAutomaticSearch', 'enableInteractiveSearch')) for i in indexers),
            f'{service}: search-capable indexer missing')
    require(downloads.get('enableCompletedDownloadHandling') is True
            and media.get('copyUsingHardlinks') is True
            and media.get('skipFreeSpaceCheckWhenImporting') is False
            and type(media.get('minimumFreeSpaceWhenImporting')) is int
            and media['minimumFreeSpaceWhenImporting'] >= 100,
            f'{service}: import/hardlink/storage policy drift')
    for implementation, host in [('QBittorrent', 'gluetun'), ('Sabnzbd', 'sabnzbd')]:
        selected = [c for c in clients if c.get('implementation') == implementation and c.get('enable') is True]
        require(selected, f'{service}: enabled download client missing')
        for client in selected:
            fields = {f['name']: f.get('value') for f in client.get('fields', [])}
            require(fields.get('movieCategory' if service == 'radarr' else 'tvCategory') == category
                    and fields.get('host') == host and fields.get('port') == 8080,
                    f'{service}: category or internal client endpoint drift')
    require(isinstance(library, list) and library, f'{service}: legal bounded library acceptance item is required')
    by_id = {p['id']: p for p in profiles}
    for item in library:
        require(str(item.get('path', '')).startswith(library_path + '/'), f'{service}: library path drift')
        profile = by_id.get(item.get('qualityProfileId'))
        require(profile is not None and profile.get('upgradeAllowed') is False,
                f'{service}: quality profile missing or upgrade loop enabled')
        resolutions = quality_resolutions(profile.get('items'))
        require(resolutions and all(r >= 1080 for r in resolutions), f'{service}: profile allows sub-HD releases')


def arr_policy(root, api_factory, protect):
    apis = {}
    for service, port in [('radarr', 7878), ('sonarr', 8989), ('prowlarr', 19696)]:
        path = root / 'config' / service / 'config.xml'
        protect(path)
        config = ET.fromstring(path.read_bytes())
        key = config.findtext('ApiKey', '')
        require(re.fullmatch(r'[a-fA-F0-9]{32}', key), f'{service}: API credential missing')
        # Requiring authentication is part of private administration, even on loopback.
        require(config.findtext('AuthenticationMethod', '').lower() not in {'', 'none'}
                and config.findtext('AuthenticationRequired', '').lower() not in {'disabledforlocaladdresses', 'disabled'},
                f'{service}: application authentication bypass enabled')
        apis[service] = api_factory(f'http://127.0.0.1:{port}', {'X-Api-Key': key})
    indexers = apis['prowlarr'].request('/api/v1/indexer')
    apps = apis['prowlarr'].request('/api/v1/applications')
    require(isinstance(indexers, list) and any(i.get('enable') is True for i in indexers),
            'Prowlarr enabled indexer missing')
    for name in ('Radarr', 'Sonarr'):
        require(any(a.get('name') == name and a.get('enable') is True and a.get('syncLevel') == 'fullSync' for a in apps),
                'Prowlarr full-sync application missing')
    validate_arr(apis['radarr'], 'radarr', 'radarr', '/data/media/movies')
    validate_arr(apis['sonarr'], 'sonarr', 'sonarr', '/data/media/tv')


def plex_policy(root, api_factory, protect):
    path = root / 'config/plex/Library/Application Support/Plex Media Server/Preferences.xml'
    protect(path)
    before = ET.fromstring(path.read_bytes())
    token = before.get('PlexOnlineToken')
    require(token, 'Plex owner claiming is required before policy validation')
    api = api_factory('http://127.0.0.1:32400', {'X-Plex-Token': token})
    status, _ = api.request('/identity', structured=False)
    require(status == 200, 'Plex identity endpoint unavailable')
    policy = {'FSEventLibraryUpdatesEnabled': '1', 'FSEventLibraryPartialScanEnabled': '1',
              'ScheduledLibraryUpdatesEnabled': '1', 'ScheduledLibraryUpdateInterval': '1800'}
    api.request('/:/prefs?' + urllib.parse.urlencode(policy),
                method='PUT', structured=False)
    after = ET.fromstring(path.read_bytes())
    require(all(after.get(k) == v for k, v in policy.items()), 'Plex scan policy did not persist')
    _, payload = api.request('/library/sections', structured=False)
    sections = ET.fromstring(payload)
    for kind, target in [('movie', '/data/media/movies'), ('show', '/data/media/tv')]:
        require(any(section.get('type') == kind and any(location.get('path') == target for location in section.findall('Location'))
                    for section in sections.findall('Directory')), 'Plex canonical library root missing')
    # Remote discovery/playback is a distinct owner/client acceptance test.
    return {'local_policy': 'verified', 'tailscale_remote': 'not_verified'}


def applications(stack, api_factory, protect):
    sab_policy(stack.root, int(stack.env['MINIMUM_FREE_GIB']), api_factory, protect)
    arr_policy(stack.root, api_factory, protect)
    plex = plex_policy(stack.root, api_factory, protect)
    for service, port, path in [('jellyfin', 8096, '/health'),
                               ('seerr', 5055, '/api/v1/settings/public'),
                               ('seerr-plex', 5056, '/api/v1/settings/public')]:
        status, _ = api_factory(f'http://127.0.0.1:{port}').request(path, structured=False)
        require(status == 200, f'{service}: HTTP readiness unavailable')
    return {'sab_arr_policy': 'verified', 'plex': plex,
            'book_workflow': 'not_verified', 'hardware_transcoding': 'not_verified',
            'reboot_acceptance': 'not_verified'}
