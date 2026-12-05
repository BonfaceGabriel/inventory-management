#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python="${DEMO_PYTHON:-$root/.venv-demo/bin/python}"

case "${1:-}" in
  a)
    branch="Branch A"
    port=8011
    quantity=4
    relay='[{"name":"Branch B","url":"http://127.0.0.1:8012"}]'
    ;;
  b)
    branch="Branch B"
    port=8012
    quantity=3
    relay='[]'
    ;;
  *)
    echo "Usage: bash demo/run-branch.sh {a|b} {reset|serve}" >&2
    exit 2
    ;;
esac

cd "$root/backend"
demo_env=(
  "PATH=$PATH" "LANG=${LANG:-C.UTF-8}" "DJANGO_LOAD_DOTENV=false"
  "DATABASE_HOST=127.0.0.1" "DATABASE_PORT=15432"
  "DATABASE_NAME=dweche_stockist_demo_$1"
  "DATABASE_USER=stockist_demo" "DATABASE_PASSWORD=stockist_demo_local"
  "REDIS_URL=redis://127.0.0.1:16379/0" "CHANNELS_REDIS_PREFIX=stockist_demo_$1"
  "BRANCH_NAME=$branch" "PAYMENT_RELAY_TARGETS=$relay"
  "DEMO_OPENING_STOCK=$quantity" "BI_AGENT_API_KEY=local-demo-bi-$1"
  "VITE_INVENTORY_API_KEY=local-demo-catalog"
  "CORS_ALLOWED_ORIGINS=http://127.0.0.1:5173,http://127.0.0.1:5174"
  "CSRF_TRUSTED_ORIGINS=http://127.0.0.1:5173,http://127.0.0.1:5174"
)

case "${2:-}" in
  reset)
    env -i "${demo_env[@]}" "$python" manage.py migrate --noinput
    env -i "${demo_env[@]}" "$python" manage.py flush --noinput
    env -i "${demo_env[@]}" "$python" manage.py shell < "$root/demo/seed.py"
    ;;
  serve)
    exec env -i "${demo_env[@]}" "$python" -m daphne -b 127.0.0.1 -p "$port" management.asgi:application
    ;;
  *)
    echo "Usage: bash demo/run-branch.sh {a|b} {reset|serve}" >&2
    exit 2
    ;;
esac
