#!/usr/bin/env bash
# Install node_modules for the StressWeb sites we need, then share them with
# the perturbation variants (every variant of a project has an identical
# package.json, and the harness symlinks node_modules into its temp
# workspace, so one install per project is enough).
#
# Two things about this machine that the stock instructions miss:
#   * ~/.npmrc points at registry.npm.taobao.org, whose certificate expired,
#     so every install dies with CERT_HAS_EXPIRED -> we pass --registry.
#   * the default node is v17, too old for parts of the react-scripts 5 tree
#     -> we use the nvm-installed v20 if it is there.
#
# Usage:  bash install_sites.sh [PRD_dir ...]      (default: note + ecom)

set -u
ROOT="$HOME/Documents/Claude/cse5539_project"
SITES="$ROOT/stressweb/websites"
LOGS="$ROOT/logs"
REGISTRY="https://registry.npmjs.org"
# the shared cache in ~/.npm holds entries from the dead taobao registry whose
# integrity metadata npm cannot read any more ("Cannot read properties of null
# (reading 'pickAlgorithm')"), so this install gets a cache of its own rather
# than us clearing 471MB that belongs to the user's other projects
CACHE="$ROOT/.npm-cache"
mkdir -p "$LOGS" "$CACHE"

# prefer node 20 from nvm, without changing the user's default
for v in v20.20.2 v22 v20; do
  if [ -x "$HOME/.nvm/versions/node/$v/bin/node" ]; then
    export PATH="$HOME/.nvm/versions/node/$v/bin:$PATH"
    break
  fi
done
NPM_FLAGS=(--registry="$REGISTRY" --cache="$CACHE" --no-audit --no-fund)
echo "node $(node -v), npm $(npm -v)"
echo "registry $REGISTRY"
echo "cache    $CACHE"
case "$(node -v)" in
  v1[0-7].*|v[0-9].*)
    echo "!! node is older than 18; parts of the react-scripts 5 tree need >=18."
    echo "   Install one with:  nvm install 20"
    exit 1 ;;
esac
echo

PROJECTS=("$@")
if [ ${#PROJECTS[@]} -eq 0 ]; then
  PROJECTS=(PRD_20260115_175319_note PRD_20260126_155324_ecom)
fi

for proj in "${PROJECTS[@]}"; do
  base="$SITES/$proj/generated-website-query-1"
  if [ ! -d "$base" ]; then
    echo "!! missing $base"; continue
  fi
  echo "=== $proj ==="
  for part in backend frontend; do
    # a previous failed run can leave a partial tree behind
    if [ -d "$base/$part/node_modules" ] && [ ! -d "$base/$part/node_modules/.package-lock.json" ] \
       && [ ! -f "$base/$part/node_modules/.package-lock.json" ]; then
      echo "  [$part] clearing partial install"
      rm -rf "$base/$part/node_modules"
    fi
    if [ -d "$base/$part/node_modules" ]; then
      echo "  [$part] already installed, skipping"
      continue
    fi
    echo "  [$part] npm install ..."
    ( cd "$base/$part" && npm install "${NPM_FLAGS[@]}" ) \
      > "$LOGS/npm_${proj}_${part}.log" 2>&1
    if [ $? -ne 0 ]; then
      echo "  [$part] FAILED -- see $LOGS/npm_${proj}_${part}.log"
      grep -m5 "npm ERR" "$LOGS/npm_${proj}_${part}.log"
      continue
    fi
    echo "  [$part] ok"
  done

  for v in "$SITES/$proj"/generated-website-query-1_*; do
    [ -d "$v" ] || continue
    for part in backend frontend; do
      tgt="$v/$part/node_modules"
      src="$base/$part/node_modules"
      [ -d "$src" ] || continue
      [ -e "$tgt" ] || ln -s "$src" "$tgt"
    done
  done
done

echo
echo "=== summary ==="
for proj in "${PROJECTS[@]}"; do
  for d in "$SITES/$proj"/generated-website-query-1*; do
    fe="MISSING"; be="MISSING"
    [ -e "$d/frontend/node_modules" ] && fe="ok"
    [ -e "$d/backend/node_modules" ]  && be="ok"
    printf "  %-58s frontend=%-7s backend=%s\n" "$(basename "$d")" "$fe" "$be"
  done
done
