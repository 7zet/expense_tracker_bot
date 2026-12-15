#!/usr/bin/env bash
# Serverda botni o'rnatadi yoki yangilaydi. Qayta ishga tushirish xavfsiz.
#   bash deploy/install.sh             o'rnatish / yangilash
#   bash deploy/install.sh --tekshir   faqat server mosligini tekshirish, hech narsa o'zgarmaydi
#   bash deploy/install.sh --docker    Docker yo'q bo'lsa, uni Ubuntu/Debian paketidan o'rnatib, keyin davom etish
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
say() { echo; echo "== $*"; }
die() { echo "XATO: $*" >&2; exit 1; }

mode=${1:-}
[[ -z $mode || $mode == --tekshir || $mode == --docker ]] || die "noma'lum parametr: $mode"
done_mark=.ornatildi

say "Server"
mem=$(awk '/MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)
disk=$(df -Pm . | awk 'NR == 2 {print $4}')
echo "Bo'sh xotira: $mem MB, bo'sh disk: $disk MB"
code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' https://api.telegram.org || true)
[[ $code != 000 ]] || die "serverdan api.telegram.org ga ulanib bo'lmadi"
echo "Telegram: ulanadi"
if [[ ! -e $done_mark ]]; then
    [[ $mem -ge 1000 ]] || die "bo'sh xotira kam, kamida 1000 MB kerak"
    [[ $disk -ge 6000 ]] || die "diskda joy kam, kamida 6000 MB kerak"
fi

if ! docker compose version >/dev/null 2>&1; then
    if [[ $mode == --docker ]]; then
        [[ $(id -u) -eq 0 ]] || die "Docker o'rnatish uchun root kerak: sudo bash deploy/install.sh --docker"
        ! command -v docker >/dev/null || die "Docker bor, lekin 'docker compose' yo'q. Uni qo'lda o'rnating"
        say "Docker o'rnatilmoqda"
        # NEEDRESTART_SUSPEND: serverdagi boshqa loyihalarning xizmatlari qayta yuklanmasin
        export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1
        apt-get update
        apt-get install -y --no-install-recommends docker.io docker-compose-v2 docker-buildx
    else
        die "Docker Compose topilmadi. O'rnatish: sudo bash deploy/install.sh --docker"
    fi
fi
docker info >/dev/null 2>&1 || die "Docker'ga ulanib bo'lmadi. Buyruqni sudo bilan bering"
echo "Docker: $(docker version --format '{{.Server.Version}}')"
if [[ $mode == --tekshir ]]; then echo; echo "Server mos keladi."; exit 0; fi

say "Sozlamalar"
if [[ ! -f .env ]]; then
    [[ -f kochirish/env ]] || die ".env topilmadi"
    cp kochirish/env .env
fi
chmod 600 .env
ai_key=ANTHROPIC_API_KEY
grep -qiE '^LLM_PROVIDER=openai' .env && ai_key=OPENAI_API_KEY
for key in TELEGRAM_TOKEN "$ai_key"; do
    grep -qE "^$key=.+" .env || die ".env da $key bo'sh"
done
if ! grep -qE '^POSTGRES_PASSWORD=.+' .env; then
    [[ ! -e $done_mark ]] || die ".env dan POSTGRES_PASSWORD o'chib ketgan, eskisini qaytaring"
    pass=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
    sed -i '/^POSTGRES_PASSWORD=/d' .env
    printf '\nPOSTGRES_PASSWORD=%s\n' "$pass" >> .env
    echo "Baza uchun yangi parol yaratildi"
fi

if ! grep -qE '^API_SESSION_SECRET=.+' .env; then
    sed -i '/^API_SESSION_SECRET=/d' .env
    printf '\nAPI_SESSION_SECRET=%s\n' "$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')" >> .env
fi

say "Yig'ish (birinchi marta bir necha daqiqa)"
docker compose build
docker compose up -d --wait postgres

if [[ ! -e $done_mark && -f kochirish/baza.dump ]]; then
    say "Ma'lumotlarni ko'chirish"
    docker compose stop bot worker api
    docker compose run --rm --no-deps -T bot \
        sh -c 'cat > /tmp/baza.dump && python -m scripts.backup restore /tmp/baza.dump' < kochirish/baza.dump
    docker compose run --rm --no-deps -T bot sh -c 'tar -xf - -C /app/data' < kochirish/demo.tar
    docker compose run --rm --no-deps -T bot python -m scripts.counts </dev/null > kochirish/serverda.txt
    diff kochirish/sonlar.txt kochirish/serverda.txt || die "yozuvlar soni mos kelmadi, bot yoqilmadi"
    echo "Barcha jadvallar va summalar mos keldi:"
    cat kochirish/serverda.txt
fi
touch "$done_mark"

say "Ishga tushirish"
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
docker compose up -d
ok=
for _ in $(seq 30); do
    sleep 2
    logs=$(docker compose logs bot --since "$since" --no-color 2>&1)
    if grep -q TelegramConflictError <<<"$logs"; then
        docker compose stop bot worker caller
        die "shu token bilan boshqa joyda ham bot ishlayapti. Avval uni to'xtating, keyin qayta urining"
    fi
    if grep -q 'Run polling for bot' <<<"$logs"; then ok=$((${ok:-0} + 1)); fi
    [[ ${ok:-0} -lt 8 ]] || break
done
docker compose ps
if [[ ${ok:-0} -eq 0 ]]; then
    echo "$logs" | tail -20
    die "bot ishga tushmadi, sababi yuqoridagi logda"
fi
for service in bot worker api caller; do
    [[ -n $(docker compose ps --status running -q "$service") ]] || die "$service ishlamayapti"
done
port=$(sed -n 's/^API_PUBLISH_PORT=//p' .env)
curl -fsS -m 10 --retry 10 --retry-delay 2 --retry-all-errors "http://127.0.0.1:${port:-8090}/api/health" >/dev/null || die "ilova serveri javob bermayapti: docker compose logs api"
rm -rf kochirish
echo
echo "TAYYOR. Telegram'da botga /start yozing. Loglar: docker compose logs -f bot worker"
