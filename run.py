import os
import subprocess
from pathlib import Path

import uvicorn


def git_info(*args):
    try:
        return subprocess.check_output(
            ['git', *args], cwd=Path(__file__).resolve().parent,
            stderr=subprocess.DEVNULL, text=True, timeout=3,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return 'unknown'


if __name__ == '__main__':
    port = int(os.getenv('PORT', '3000'))
    os.environ.setdefault('APP_URL', f'http://127.0.0.1:{port}')
    print(f"CSAI | {git_info('branch', '--show-current') or 'detached'} | "
          f"{git_info('rev-parse', '--short', 'HEAD')} | http://127.0.0.1:{port}", flush=True)
    uvicorn.run('app:app', host='127.0.0.1', port=port, access_log=False)
