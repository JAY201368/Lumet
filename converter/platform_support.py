"""Small OS boundary shared by the GUI and conversion worker."""
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys


def run_tool(command, **kwargs):
    # Windowed apps have no console; helpers must not flash one.
    if sys.platform == 'win32':
        kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        if command[1:3] == ['-Ilib', 'exiftool.pl']:
            # The Windows launcher and Perl argv use the active code page.
            # Give Perl a Unicode working directory and UTF-8 input paths.
            kwargs['cwd'] = Path(command[0]).parent
            if '-j' in command:
                first = next(i for i, arg in enumerate(command[3:], 3) if PureWindowsPath(arg).is_absolute())
                kwargs['input'] = ''.join(str(path) + '\n' for path in command[first:])
                command = [*command[:first], '-@', '-']
    return subprocess.run(command, encoding='utf-8', errors='replace', **kwargs)


def exiftool_command(home):
    if sys.platform == 'win32':
        return [str(Path(home).resolve() / 'vendor/exiftool_files/perl.exe'), '-Ilib', 'exiftool.pl']
    return ['/usr/bin/perl', str(Path(home) / 'vendor' / 'exiftool')]


def encoder_path(home):
    return Path(home) / ('encode_pana8.exe' if sys.platform == 'win32' else 'encode_pana8')


def open_path(path):
    path = str(Path(path).resolve())
    if sys.platform == 'win32':
        os.startfile(path)
    else:
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', path])
