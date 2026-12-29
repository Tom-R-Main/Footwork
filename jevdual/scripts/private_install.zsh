#!/bin/zsh -f
# Local qualification only. Verify the outer artifact before running this installer.
set -eu
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
unset PYTHONHOME PYTHONPATH PYTHONUSERBASE __PYVENV_LAUNCHER__ VIRTUAL_ENV
source_dir=${0:A:h}
cd "$source_dir"
if (( $# != 1 )) || [[ "$1" != /* || "$1" == *$'\n'* || "$1" == *$'\r'* || "$1" == *:* ]]; then
    print -u2 'Usage: ./install /absolute/path/to/new-directory (no colon or newline)'
    exit 2
fi
dest=$1
if [[ "$(/usr/bin/uname -m)" != arm64 || "$(/usr/bin/sw_vers -productVersion | cut -d. -f1)" -lt 15 ]]; then
    print -u2 'This build requires native Apple Silicon on macOS 15 or later.'
    exit 2
fi
if [[ -L payload.tar.gz || ! -f payload.tar.gz || "$(/usr/bin/shasum -a 256 payload.tar.gz)" != '@SHA256@  payload.tar.gz' ]]; then
    print -u2 'Footwork payload checksum mismatch'
    exit 1
fi
# Never overwrite or activate a previous installation. The parent must already exist.
mkdir -m 700 -- "$dest"
cd "$dest"
dest=$PWD
/usr/bin/tar -xzf "$source_dir/payload.tar.gz"
"$dest/runtime/bin/python3.14" -I -B -m venv --copies --without-pip "$dest"
[[ -f bin/python3.14 && ! -L bin/python3.14 && -O bin/python3.14 ]]
mkdir commands
ln -s ../bin/footwork commands/footwork
ln -s ../bin/footwork-capability commands/footwork-capability
"$dest/commands/footwork" --version
print -r -- "Installed in $dest. Add $dest/commands to PATH for this shell:"
printf 'export PATH=%q:"$PATH"\n' "$dest/commands"
