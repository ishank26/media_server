"""Opt-in Intel render authority and bounded, synthetic container acceptance."""
import grp
import json
import os
from pathlib import Path
import re
import stat
from typing import cast
import xml.etree.ElementTree as ET

from policy import GateError, MOUNTS, require, transcode_tmpfs

DRI = Path('/dev/dri')
DRM = Path('/sys/class/drm')
PCI = Path('/sys/bus/pci/devices')
FFMPEG = '/usr/lib/jellyfin-ffmpeg/ffmpeg'
FFPROBE = '/usr/lib/jellyfin-ffmpeg/ffprobe'
VAINFO = '/usr/lib/jellyfin-ffmpeg/vainfo'
# libva/iHD resolve a DRM device by the node's own name: renaming a host
# ``renderD<n>`` to a different container index makes va_openDriver() fail with
# "Failed to a DRM display", so the container path must keep the real index.
DEFAULT_NODE_NAME = 'renderD128'
NODE_NAME = re.compile(r'renderD(?:12[8-9]|1[3-8][0-9]|19[0-1])')
CONTAINER_NODE = '/dev/dri/' + DEFAULT_NODE_NAME


def node_path(descriptor):
    """Container-side render node path for a verified device descriptor."""
    return (descriptor or {}).get('path') or CONTAINER_NODE


def validate_options(values):
    require(values['JELLYFIN_INTEL_ACCELERATION'] in {'off', 'on'}, 'Unknown Jellyfin acceleration mode')
    require(values['PLEX_INTEL_ACCELERATION'] in {'off', 'on'}, 'Unknown Plex acceleration mode')
    require(re.fullmatch(r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]', values['INTEL_PCI']),
            'Intel PCI address must be a canonical full BDF')
    gid = values['INTEL_RENDER_GID']
    node = values['INTEL_RENDER_NODE']
    enabled = values['JELLYFIN_INTEL_ACCELERATION'] == 'on' or values['PLEX_INTEL_ACCELERATION'] == 'on'
    require(not gid if not enabled
            else re.fullmatch(r'[1-9][0-9]{0,9}', gid) and int(gid) < 2 ** 31,
            'Set the verified render GID only for an explicit Intel opt-in')
    require(not node if not enabled else NODE_NAME.fullmatch(node) is not None,
            'Set the verified render node name only for an explicit Intel opt-in')


def inspect_device(bdf, expected_gid=None, expected_node=None):
    require(re.fullmatch(r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]', bdf), 'Invalid Intel PCI address')
    source = DRI / 'by-path' / ('pci-' + bdf + '-render')
    try:
        for parent in (DRI.parent, DRI, DRI / 'by-path'):
            info = parent.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                    'Render device ancestor is not a protected root directory')
        link = source.lstat()
        require(stat.S_ISLNK(link.st_mode) and link.st_uid == 0, 'Stable render link must be root-owned')
        target = os.readlink(source)
        require(re.fullmatch(r'\.\./renderD(?:12[8-9]|1[3-8][0-9]|19[0-1])', target),
                'Stable render link must name exactly one local render node')
        node = DRI / Path(target).name
        info = node.lstat()
        require(stat.S_ISCHR(info.st_mode) and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o660,
                'Render node must be a root-owned mode-0660 character device')
        major, minor = os.major(info.st_rdev), os.minor(info.st_rdev)
        require(major == 226 and 128 <= minor <= 191 and node.name == 'renderD' + str(minor)
                and NODE_NAME.fullmatch(node.name) is not None,
                'Render character major/minor mismatch')
        require(not expected_node or expected_node == node.name,
                'Configured render node does not match the inspected Intel GPU')
        require(source.resolve(strict=True) == node and grp.getgrgid(info.st_gid).gr_name == 'render',
                'Render link/GID ownership mismatch')
        require(expected_gid is None or info.st_gid == int(expected_gid), 'Configured render GID drift')
        device = (DRM / node.name / 'device').resolve(strict=True)
        selected = (PCI / bdf).resolve(strict=True)
        require(device == selected and selected.name == bdf
                and (device / 'vendor').read_text().strip() == '0x8086'
                and (device / 'class').read_text().strip().startswith('0x03')
                and (device / 'driver').resolve(strict=True).name == 'i915'
                and (DRM / node.name / 'dev').read_text().strip() == f'{major}:{minor}',
                'Render node is not the selected Intel i915 PCI GPU')
        return {'source': str(source), 'node': node.name, 'path': '/dev/dri/' + node.name, 'pci': bdf,
                'gid': info.st_gid, 'major': major, 'minor': minor}
    except (OSError, ValueError, KeyError):
        raise GateError('Intel device identity/permissions unavailable; acceleration stays blocked') from None


def validate_overlay(path, service):
    require(service in {'jellyfin', 'plex'}, 'Intel overlay service is not approved')
    try:
        value = json.loads('\n'.join(l for l in path.read_text().splitlines() if not l.startswith('#')))
    except (OSError, ValueError):
        raise GateError('Intel overlay unavailable or invalid') from None
    expected = {'services': {service: {'devices': [{'source': '/dev/dri/by-path/pci-${INTEL_PCI}-render',
                 'target': '/dev/dri/${INTEL_RENDER_NODE}', 'permissions': 'rw'}],
                 'group_add': ['${INTEL_RENDER_GID}']}}}
    require(value == expected, 'Intel overlay may grant only one render node, under its real index, and its group')


def live_devices(name, host, intel, uid, gid, intel_services=()):
    require(not host.get('DeviceRequests') and not host.get('DeviceCgroupRules')
            and host.get('Runtime', 'runc') in {'runc', ''}, 'Unreviewed live GPU/runtime authority')
    devices = host.get('Devices') or []
    if name == 'gluetun':
        expected = [{'PathOnHost': '/dev/net/tun', 'PathInContainer': '/dev/net/tun', 'CgroupPermissions': 'rwm'}]
    elif name in intel_services and intel is not None:
        expected = [{'PathOnHost': intel['source'], 'PathInContainer': node_path(intel), 'CgroupPermissions': 'rw'}]
    else:
        expected = []
    require(devices == expected, f'{name}: live device mapping drift')
    require(host.get('GroupAdd') in ([str(intel['gid'])],) if name in intel_services and intel is not None
            else not host.get('GroupAdd'), f'{name}: live supplementary group drift')
    cache = {'/transcode': transcode_tmpfs(uid, gid)} if name == 'jellyfin' else {}
    require((host.get('Tmpfs') or {}) == cache, f'{name}: live bounded cache drift')
    if name == 'plex':
        mounts = host.get('Mounts') or []
        transcode = [m for m in mounts if m.get('Target') == '/transcode']
        require(len(transcode) == 1 and transcode[0].get('Type') == 'tmpfs'
                and transcode[0].get('TmpfsOptions') == {'SizeBytes': 536870912, 'Mode': 1023}
                and transcode[0].get('ReadOnly', False) is False,
                'Plex live transcode tmpfs size/mode drift')


def live_transcode_mounts(name, mounts):
    """Validate the top-level Docker inspect view of a bounded transcode tmpfs.

    Docker 29 reports Compose's short-form Jellyfin ``tmpfs`` only in
    ``HostConfig.Tmpfs``. Plex's long-form Compose mount also appears in the
    top-level ``Mounts`` array. ``live_devices`` validates the authoritative
    HostConfig size/owner/mode for Jellyfin and HostConfig.Mounts options for
    Plex; this helper validates the corresponding top-level view without
    requiring Docker to duplicate short-form tmpfs mounts there.
    """
    require(name in {'jellyfin', 'plex'} and isinstance(mounts, list)
            and all(isinstance(mount, dict) for mount in mounts),
            'Unknown live transcode mount inventory')
    transcode = [mount for mount in mounts if mount.get('Destination') == '/transcode']
    if name == 'plex' or transcode:
        require(len(transcode) == 1 and transcode[0].get('Type') == 'tmpfs'
                and transcode[0].get('RW') is True,
                f'{name}: live transcode tmpfs mount drift')
    binds = [mount for mount in mounts if mount not in transcode]
    expected = MOUNTS[name]
    require(len(binds) == len(expected)
            and {mount.get('Destination') for mount in binds} == set(expected),
            f'{name}: live bind mount inventory drift')
    for mount in binds:
        target = mount['Destination']
        require(mount.get('Type') == 'bind' and mount.get('RW') is (not expected[target][1]),
                f'{name}: live bind mount type/access drift')
    return binds


def encoding_policy(enabled, device=None):
    return {'HardwareAccelerationType': 'vaapi' if enabled else 'none', 'VaapiDevice': device or CONTAINER_NODE,
            'TranscodingTempPath': '/transcode', 'EnableHardwareEncoding': 'true' if enabled else 'false',
            'EnableTonemapping': 'false', 'EnableVppTonemapping': 'false',
            'EnableIntelLowPowerH264HwEncoder': 'false', 'EnableIntelLowPowerHevcHwEncoder': 'false',
            'AllowHevcEncoding': 'false', 'AllowAv1Encoding': 'false',
            'EncodingThreadCount': '2', 'EnableThrottling': 'true', 'ThrottleDelaySeconds': '60',
            'EnableSegmentDeletion': 'true', 'SegmentKeepSeconds': '30'}


def cache_statistics(payload, service='jellyfin'):
    match = re.fullmatch(rb'tmpfs:([0-9]+):([0-9]+)', payload)
    require(match is not None and int(match[1]) * int(match[2]) == 536870912,
            f'{service.capitalize()} transcode cache is not the bounded 512 MiB tmpfs')


def verified_intel(stack, service, message):
    """Return the verified Intel descriptor, narrowing the optional stack field."""
    intel = stack.intel
    require(intel is not None and service in stack.intel_services, message)
    return cast(dict, intel)


def capabilities(stack):
    """Require the configured Jellyfin identity to open the fixed Intel VAAPI node.

    Do not use ``test -r/-w`` as an authorization predicate: its access check
    can disagree with the DRM device open performed by libva in this container.
    The fixed ``vainfo`` DRM probe is the actual open/capability check, while
    the separate container identity, supplementary group, and live device
    checks continue to constrain which process can make that open.
    """
    require(stack.intel is not None and 'jellyfin' in stack.intel_services,
            'Jellyfin Intel acceleration must be explicitly opted in')
    descriptor = verified_intel(stack, 'jellyfin', 'Jellyfin Intel acceleration must be explicitly opted in')
    uid = stack.env['MEDIA_SERVER_UID']
    groups = stack.execute('jellyfin', 'id', '-G', user=uid).stdout.decode().split()
    require(str(descriptor['gid']) in groups, 'Jellyfin service UID lacks render group access')
    result = stack.execute('jellyfin', 'env', 'LIBVA_DRIVER_NAME=iHD', VAINFO,
                           '--display', 'drm', '--device', node_path(descriptor), user=uid)
    validate_vainfo(result.stdout)


def plex_capabilities(stack):
    descriptor = verified_intel(stack, 'plex', 'Plex Intel acceleration must be explicitly opted in')
    groups = stack.execute('plex', 'id', '-G', 'plex', user='plex').stdout.decode().split()
    require(str(descriptor['gid']) in groups, 'Plex service user lacks the render group')
    for mode in ('-r', '-w'):
        stack.execute('plex', 'test', mode, node_path(descriptor), user='plex')


def validate_vainfo(payload):
    require(len(payload) <= 65536, 'VAAPI capability response oversized')
    text = payload.decode('utf-8', errors='replace')
    require('Driver version: Intel iHD driver' in text
            and re.search(r'VAProfileH264Main\s*:\s*VAEntrypointVLD\b', text)
            and re.search(r'VAProfileH264Main\s*:\s*VAEntrypointEncSlice\b', text),
            'Intel iHD H264 decode/encode capabilities unavailable')


def encoding_snapshot(path, protect):
    protect(path)
    with path.open('rb') as source:
        raw = source.read(1024 ** 2 + 1)
    require(len(raw) <= 1024 ** 2 and b'<!' not in raw, 'Jellyfin encoding configuration oversized/unsupported')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise GateError('Jellyfin encoding configuration invalid') from None
    require(root.tag == 'EncodingOptions' and len({c.tag for c in root}) == len(root),
            'Jellyfin encoding root/duplicate fields unsupported')
    return root, raw


def encoding_xml(path, protect):
    return encoding_snapshot(path, protect)[0]


def encoding_check(root, enabled, protect, allow_empty=False, device=None):
    path = root / 'config/jellyfin/encoding.xml'
    if allow_empty and not path.exists():
        require(not any((root / 'config/jellyfin').iterdir()), 'Jellyfin state missing encoding configuration')
        require(not enabled, 'Initialize Jellyfin locally with acceleration OFF before opt-in')
        return
    xml = encoding_xml(path, protect)
    require(all(xml.findtext(k) == v for k, v in encoding_policy(enabled, device).items())
            and [c.text for c in xml.findall('HardwareDecodingCodecs/string')] == (['h264'] if enabled else []),
            'Jellyfin encoding/cache policy drift; run explicit jellyfin-configure after stopping it')


def configure(stack, protect, write):
    stack.config()
    stack.compose('stop', '--timeout', '20', 'jellyfin')
    item = stack.inspect_optional('jellyfin')
    require(item is None or isinstance(item, dict) and isinstance(item.get('State'), dict)
            and item['State'].get('Running') is False,
            'Stop Jellyfin before editing encoding configuration')
    path = stack.root / 'config/jellyfin/encoding.xml'
    xml, original = encoding_snapshot(path, protect)
    # Retain the complete prior configuration for local rollback; no overwrite.
    previous = path.with_name('encoding.before-native-' + os.urandom(6).hex() + '.xml')
    write(previous, original)
    enabled = 'jellyfin' in stack.intel_services
    device = node_path(stack.intel)
    for key, value in encoding_policy(enabled, device).items():
        element = xml.find(key)
        if element is None:
            element = ET.SubElement(xml, key)
        element.text = value
    codecs = xml.find('HardwareDecodingCodecs')
    if codecs is None:
        codecs = ET.SubElement(xml, 'HardwareDecodingCodecs')
    codecs.clear()
    if enabled:
        ET.SubElement(codecs, 'string').text = 'h264'
    write(path, ET.tostring(xml, encoding='utf-8', xml_declaration=True))
    encoding_check(stack.root, enabled, protect, device=device)


def ffmpeg_commands(directory, device=None):
    """Fixed two-second H264 fixture; mandatory hardware frames prohibit fallback."""
    source, encoded = directory + '/source.mp4', directory + '/encoded.mp4'
    common = [FFMPEG, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y']
    return [common + ['-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24', '-t', '2', '-an',
                      '-c:v', 'libx264', '-profile:v', 'main', '-threads', '2', '-pix_fmt', 'yuv420p', '-fs', '8388608', source],
            common + ['-hwaccel', 'vaapi', '-hwaccel_device', device or CONTAINER_NODE,
                      '-hwaccel_output_format', 'vaapi', '-i', source, '-t', '2', '-an',
                      '-vf', 'scale_vaapi=w=160:h=90:format=nv12', '-c:v', 'h264_vaapi',
                      '-b:v', '500k', '-fs', '8388608', encoded],
            [FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
             'stream=codec_name,width,height,nb_frames:format=duration', '-of', 'json', encoded],
            common + ['-i', encoded, '-t', '2', '-an', '-f', 'null', '-']]


def fixture_result(payload):
    try:
        item = json.loads(payload)
        streams = item['streams']
        require(len(streams) == 1 and streams[0]['codec_name'] == 'h264'
                and streams[0]['width'] == 160 and streams[0]['height'] == 90
                and 40 <= int(streams[0]['nb_frames']) <= 50
                and 1.5 <= float(item['format']['duration']) <= 2.5, 'Intel output fixture invalid')
    except (ValueError, KeyError, TypeError):
        raise GateError('Intel output fixture metadata unavailable') from None


def acceptance(stack, protect):
    stack.config()
    require(stack.intel is not None and 'jellyfin' in stack.intel_services,
            'Jellyfin Intel acceleration is OFF; no GPU acceptance runs')
    stack.containment(('jellyfin',))
    device = node_path(verified_intel(stack, 'jellyfin', 'Jellyfin Intel acceleration is OFF; no GPU acceptance runs'))
    encoding_check(stack.root, True, protect, device=device)
    uid = stack.env['MEDIA_SERVER_UID']
    run = lambda *args: stack.execute('jellyfin', *args, user=uid)
    capabilities(stack)
    directory = '/transcode/native-intel-test-' + os.urandom(8).hex()
    run('mkdir', '-m', '700', directory)
    try:
        commands = ffmpeg_commands(directory, device)
        run(*commands[0])
        run('env', 'LIBVA_DRIVER_NAME=iHD', *commands[1])
        fixture_result(run(*commands[2]).stdout)
        run(*commands[3])
    finally:
        # Delete only the two fixed synthetic files and private test directory.
        run('rm', '-f', directory + '/source.mp4', directory + '/encoded.mp4')
        run('rmdir', directory)
    return {'container_h264_hardware_decode_filter_encode': 'verified',
            'jellyfin_client_forced_transcode': 'not_verified', 'direct_play': 'not_verified',
            'other_codecs_hdr_concurrency_reboot': 'not_verified'}
