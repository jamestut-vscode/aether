#!/usr/bin/env zsh
cd "${0:a:h}"
cd "$(git rev-parse --show-toplevel)"

function rimraf {
    if [[ -e "$1" ]]
    then
        echo rm -rf "$1"
        rm -rf "$1"
    fi
}

rimraf work/packaging
rimraf work/derivedreh
rimraf work/trim-markers
for I in work/Aether-*(N) work/aether-*(N) work/vscode/out-*(N)
do
    rimraf "$I"
done
rimraf work/vscode/.build
rimraf work/vscode/node_modules/.postinstall-state
rimraf work/vscode/node_modules/.postinstall-state-contents
