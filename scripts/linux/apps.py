"""Native equivalents of the inherited SAB/ARR/Plex application policy gates."""
import re
import copy
import json
import secrets
import xml.etree.ElementTree as ET
import urllib.parse

from policy import require


def arr_bootstrap(stack, api_factory, protect, atomic_write):
    """Configure empty authenticated Arr apps, without admitting any download work.

    Private pre-change journals contain application credentials. No search,
    import, refresh, indexer, download-client or Plex commands are issued.
    """
    apis, keys, snapshots, plans = {}, {}, {}, {}
    for service, port in [('radarr', 7878), ('sonarr', 8989), ('prowlarr', 19696)]:
        path = stack.root / 'config' / service / 'config.xml'
        protect(path)
        config = ET.fromstring(path.read_bytes())
        key = config.findtext('ApiKey', '')
        require(re.fullmatch(r'[a-fA-F0-9]{32}', key), f'{service}: API credential unavailable')
        require(config.findtext('AuthenticationMethod', '').lower() in {'forms', 'basic'}
                and config.findtext('AuthenticationRequired', '').lower() == 'enabled',
                f'{service}: finish local owner authentication with no local bypass first')
        require(config.findtext('UrlBase', '') in {'', '/'}, f'{service}: non-default URL base unsupported')
        keys[service] = key
        apis[service] = api_factory(f'http://127.0.0.1:{port}', {'X-Api-Key': key})

    def empty_work():
        require(apis['prowlarr'].request('/api/v1/indexer') == [],
                'Prowlarr indexers must remain empty during core setup')
        require(apis['prowlarr'].request('/api/v1/downloadclient') == [],
                'Prowlarr download clients must remain empty during core setup')
        for service in ('radarr', 'sonarr'):
            api = apis[service]
            for endpoint in ('indexer', 'downloadclient', 'importlist', 'movie' if service == 'radarr' else 'series'):
                require(api.request('/api/v3/' + endpoint) == [],
                        f'{service}: existing work/integrations require a separate migration')
            queue = api.request('/api/v3/queue?page=1&pageSize=1')
            require(type(queue.get('totalRecords')) is int and queue['totalRecords'] == 0,
                    f'{service}: queue must be empty during core setup')

    empty_work()
    profile_name = 'Maxcaddy 1080p+ (no upgrades)'
    for service, root in [('radarr', '/data/media/movies'), ('sonarr', '/data/media/tv')]:
        api = apis[service]
        media = api.request('/api/v3/config/mediamanagement')
        roots = api.request('/api/v3/rootfolder')
        profiles = api.request('/api/v3/qualityprofile')
        require(isinstance(media, dict) and type(media.get('id')) is int
                and isinstance(roots, list) and isinstance(profiles, list),
                f'{service}: unsupported configuration response')
        require(all(r.get('path') == root for r in roots) and len(roots) <= 1,
                f'{service}: existing root folders require explicit migration')
        desired_media = copy.deepcopy(media)
        desired_media.update(copyUsingHardlinks=True, skipFreeSpaceCheckWhenImporting=False,
                             minimumFreeSpaceWhenImporting=100)
        existing = [p for p in profiles if p.get('name') == profile_name]
        require(len(existing) <= 1, f'{service}: duplicate managed quality profiles')
        schema = api.request('/api/v3/qualityprofile/schema')
        require(isinstance(schema, dict) and schema, f'{service}: quality schema unavailable')
        profile = copy.deepcopy(existing[0] if existing else schema)
        allowed_ids = []

        def choose(items):
            require(isinstance(items, list), f'{service}: unsupported quality schema')
            for item in items:
                if item.get('items'):
                    choose(item['items'])
                    item['allowed'] = any(i.get('allowed') is True for i in item['items'])
                else:
                    quality = item.get('quality') or {}
                    resolution = quality.get('resolution')
                    item['allowed'] = type(resolution) is int and resolution >= 1080
                    if item['allowed']:
                        require(type(quality.get('id')) is int, f'{service}: quality ID unavailable')

        choose(profile.get('items'))
        for item in profile['items']:
            if item.get('allowed') is True:
                cutoff_id = item.get('id') if item.get('items') else item['quality']['id']
                require(type(cutoff_id) is int and cutoff_id > 0, f'{service}: cutoff ID unavailable')
                allowed_ids.append(cutoff_id)
        require(allowed_ids, f'{service}: no supported HD quality available')
        profile.update(name=profile_name, upgradeAllowed=False, cutoff=allowed_ids[-1])
        if not existing:
            profile.pop('id', None)
        snapshots[service] = {'media': media, 'roots': roots, 'profiles': profiles}
        plans[service] = (root, desired_media, profile, bool(existing))

    api = apis['prowlarr']
    apps = api.request('/api/v1/applications')
    schema = api.request('/api/v1/applications/schema')
    require(isinstance(apps, list) and isinstance(schema, list), 'Prowlarr application schema unavailable')
    require(len(apps) <= 2 and all(a.get('name') in {'Radarr', 'Sonarr'}
            and a.get('implementation') == a.get('name') for a in apps),
            'Existing Prowlarr applications require explicit migration')
    app_plans = []
    for name, port in [('Radarr', 7878), ('Sonarr', 8989)]:
        found = [a for a in apps if a.get('name') == name]
        templates = [a for a in schema if a.get('implementation') == name]
        require(len(found) <= 1 and len(templates) == 1, 'Prowlarr application schema drift')
        app = copy.deepcopy(templates[0])
        if found:
            require(type(found[0].get('id')) is int, 'Prowlarr application ID unavailable')
            app['id'] = found[0]['id']
        fields = {f['name']: f for f in app.get('fields', [])}
        require({'baseUrl', 'prowlarrUrl', 'apiKey', 'syncCategories'} <= fields.keys(),
                'Prowlarr application fields unavailable')
        categories = fields['syncCategories'].get('value')
        require(isinstance(categories, list) and categories
                and all(type(c) is int and (2000 <= c < 3000 if name == 'Radarr' else 5000 <= c < 6000)
                        for c in categories), 'Prowlarr default sync categories unavailable')
        for field in ('authUsername', 'authPassword'):
            if field in fields:
                fields[field]['value'] = ''
        for key, value in {'baseUrl': f'http://{name.lower()}:{port}',
                           'prowlarrUrl': 'http://prowlarr:9696',
                           'apiKey': keys[name.lower()]}.items():
            fields[key]['value'] = value
        app.update(name=name, enable=True, syncLevel='fullSync', tags=[])
        if not found:
            app.pop('id', None)
        app_plans.append((app, bool(found)))
    snapshots['prowlarr'] = {'applications': apps}
    state = stack.root / 'state'
    protect(state, directory=True)
    journal = state / ('arr-before-' + secrets.token_hex(12) + '.json')
    require(not journal.exists(), 'ARR journal collision')
    atomic_write(journal, json.dumps(snapshots, allow_nan=False))
    protect(journal)
    # Preserve originals; failed/partial API transactions remain safe and can be
    # retried only while libraries, queues, clients and indexers are still empty.
    for service in ('radarr', 'sonarr'):
        api = apis[service]
        root, media, profile, existing = plans[service]
        empty_work()
        api.request('/api/v3/config/mediamanagement/' + str(media['id']), method='PUT',
                    json_body=media)
        if not snapshots[service]['roots']:
            api.request('/api/v3/rootfolder', method='POST', json_body={'path': root})
        endpoint = '/api/v3/qualityprofile' + ('/' + str(profile['id']) if existing else '')
        api.request(endpoint, method='PUT' if existing else 'POST', json_body=profile)
        actual_media = api.request('/api/v3/config/mediamanagement')
        actual_roots = api.request('/api/v3/rootfolder')
        actual = [p for p in api.request('/api/v3/qualityprofile') if p.get('name') == profile_name]
        require(all(actual_media.get(k) == media[k] for k in
                ('copyUsingHardlinks', 'skipFreeSpaceCheckWhenImporting', 'minimumFreeSpaceWhenImporting'))
                and len(actual_roots) == 1 and actual_roots[0].get('path') == root
                and len(actual) == 1 and actual[0].get('upgradeAllowed') is False
                and type(actual[0].get('cutoff')) is int and actual[0]['cutoff'] == profile['cutoff'],
                f'{service}: configuration did not persist')
        resolutions = quality_resolutions(actual[0].get('items'))
        require(resolutions and all(r >= 1080 for r in resolutions), f'{service}: quality policy did not persist')
    for app, existing in app_plans:
        empty_work()
        endpoint = '/api/v1/applications' + ('/' + str(app['id']) if existing else '')
        apis['prowlarr'].request(endpoint, method='PUT' if existing else 'POST', json_body=app)
    actual_apps = apis['prowlarr'].request('/api/v1/applications')
    for desired, _ in app_plans:
        found = [a for a in actual_apps if a.get('name') == desired['name']]
        require(len(found) == 1 and found[0].get('enable') is True
                and found[0].get('syncLevel') == 'fullSync',
                'Prowlarr application linkage did not persist')
        fields = {f['name']: f.get('value') for f in found[0].get('fields', [])}
        expected = {f['name']: f.get('value') for f in desired['fields']}
        require(all(fields.get(k) == expected[k] for k in ('baseUrl', 'prowlarrUrl', 'syncCategories')),
                'Prowlarr internal endpoints did not persist')
        # Prowlarr deliberately masks secret fields on GET. Creation/update
        # performs its own application connection check; never print the key.
        require(fields.get('apiKey') in {expected['apiKey'], '********'},
                'Prowlarr API linkage credential unavailable')
    empty_work()
    return {'arr_core': 'configured_and_read_back', 'quality_profile': profile_name,
            'library_assignment': 'pending_owner_media', 'download_clients': 'not_configured',
            'indexers': 'not_configured', 'plex_owner_setup': 'pending',
            'privacy_download_playback_reboot_acceptance': 'not_verified'}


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
    disabled = frozenset(name for name in stack.env.get('DISABLED_SERVICES', '').split(',') if name)
    plex = {'local_policy': 'disabled'} if 'plex' in disabled else plex_policy(stack.root, api_factory, protect)
    for service, port, path in [('jellyfin', 8096, '/health'),
                               ('seerr', 5055, '/api/v1/settings/public'),
                               ('seerr-plex', 5056, '/api/v1/settings/public')]:
        if service in disabled:
            continue
        status, _ = api_factory(f'http://127.0.0.1:{port}').request(path, structured=False)
        require(status == 200, f'{service}: HTTP readiness unavailable')
    return {'sab_arr_policy': 'verified', 'plex': plex,
            'book_workflow': 'not_verified', 'hardware_transcoding': 'not_verified',
            'reboot_acceptance': 'not_verified'}
