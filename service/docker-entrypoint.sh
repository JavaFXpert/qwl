#!/bin/sh
# Start the service as the unprivileged user 'qwl'. A disk the host mounts at QWL_HOME can belong to root, so
# when started as root, give the top of QWL_HOME to qwl first (everything under it is written by qwl).
set -e
mkdir -p "$QWL_HOME"
if [ "$(id -u)" = 0 ]; then
    chown qwl:qwl "$QWL_HOME"
    exec setpriv --reuid=qwl --regid=qwl --init-groups env HOME=/home/qwl "$@"
fi
exec "$@"
