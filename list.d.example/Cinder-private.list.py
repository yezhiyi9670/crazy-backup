import fnmatch

from api import API
from .utils import paths

DEVICE_NAME = 'Cinder'

def enroll(api: API):
    with api.config(
        group=f'{DEVICE_NAME}/private',
        src=f'{paths.HOME}',
        dst=f'{paths.PORTABLE_AUTO_BACKUP_DST}/Device-{DEVICE_NAME}/'
    ):
        enroll_in(api)

def enroll_in(api: API):
    with api.config(
        group=f'This/meta'
    ):
        api.backup(src='This:/Self', dst='_BackupTool')

    with api.config(
        group=f'{DEVICE_NAME}/projects',
        both='Projects'
    ):
        enroll_children_with_blacklist(api)
    
    with api.config(
        group=f'{DEVICE_NAME}/media',
        dst='Media'
    ):
        api.backup(both='Music')
        api.backup(both='Pictures')
        api.backup(both='Videos')
    
    with api.config(
        group=f'{DEVICE_NAME}/ssh',
        src='.ssh',
        dst='ssh/.ssh'
    ):
        api.backup()

    with api.config(
        group=f'{DEVICE_NAME}/app_data',
        dst='AppData'
    ):
        with api.config(src='.config', dst='config'):
            api.backup(both='environment.d')
            api.backup(both='systemd/user')
            api.backup(both='menus')
            with api.config(both='libreoffice'):
                for profile in api.src_listdir():
                    if profile.startswith('.') or not api.src_isdir(src=profile):
                        continue
                    with api.config(both=profile):
                        api.backup(both='user')
            # All *rc regular files
            for item in api.src_listdir():
                if item.endswith('rc') and api.src_isfile(src=item):
                    api.backup(both=item)
        with api.config(src='.local/state', dst='local_state'):
            pass
        with api.config(src='.local/share', dst='local_share'):
            api.backup(both='fcitx5/rime')
            api.backup(both='color-schemes')
            api.backup(both='org.kde.syntax-highlighting/themes')
        with api.config(src='.var/app', dst='flatpak_var_app'):
            api.backup(both='org.kde.kolourpaint/config')
            api.backup(both='org.kde.krita/config')
        with api.config(dst='home_dotfile'):
            api.backup(src='.vscode-oss', dst='vscode-oss')
            api.backup(src='.bashrc', dst='bashrc')
            with api.config(src='.zotero/zotero', dst='zotero/zotero'):
                for profile in api.src_listdir():
                    if profile.startswith('.') or not api.src_isdir(src=profile):
                        continue
                    with api.config(both=profile):
                        api.backup(both='extensions')

def enroll_children_with_blacklist(api: API):
    blacklist = api.src_readflatlist(src='backup_blacklist.txt')
    for item in api.src_listdir():
        if any(map(lambda p: fnmatch.fnmatch(item, p), blacklist)):
            continue
        api.backup(both=item)
