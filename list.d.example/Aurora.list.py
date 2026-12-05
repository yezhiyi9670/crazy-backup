from api import API
from .utils import paths

DEVICE_NAME = 'Aurora'

def enroll(api: API):
    with api.config(
        group=f'{DEVICE_NAME}/common',
        src=f'{DEVICE_NAME}:/sdcard/',
        dst=f'{paths.PORTABLE_AUTO_BACKUP_DST}/Device-{DEVICE_NAME}/'
    ):
        enroll_in(api)

def enroll_in(api: API):
    api.backup(both='DCIM')
    api.backup(both='Recordings')
    api.backup(both='Documents')
    api.backup(both='NeoBackup')
    api.backup(both='ManualBackups')
    api.backup(both='SoftwareLibrary')
    api.backup(both='Fox/.foxs')
