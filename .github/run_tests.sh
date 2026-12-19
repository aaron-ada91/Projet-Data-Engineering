#!/usr/bin/env bash
# Lance les tests pytest d'une partie du projet, utilisé par la CI.
# Usage : .github/run_tests.sh <dossier>
set -euo pipefail

dir="${1:?dossier manquant}"

if [ ! -d "$dir" ]; then
  echo "::notice::$dir/ n'existe pas encore : aucun test à lancer."
  exit 0
fi

python -m pip install --quiet --upgrade pip
python -m pip install --quiet pytest
if [ -f "$dir/requirements.txt" ]; then
  python -m pip install --quiet -r "$dir/requirements.txt"
fi

# Code 5 de pytest = aucun test trouvé : normal au début d'une partie.
set +e
python -m pytest "$dir" -q
code=$?
set -e

if [ "$code" -eq 5 ]; then
  echo "::notice::$dir/ ne contient encore aucun test."
  exit 0
fi
exit "$code"
