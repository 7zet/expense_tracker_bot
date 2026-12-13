#!/usr/bin/env bash
# Botni serverga ko'chirish uchun bitta faylga yig'adi. Bot hozir ishlab turgan kompyuterda bajariladi.
#   bash deploy/pack.sh          kod + .env + baza. Bu yerdagi bot to'xtaydi!
#   bash deploy/pack.sh --kod    faqat kod (serverdagi botni yangilash uchun). Hech narsa to'xtamaydi
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
die() { echo "XATO: $*" >&2; exit 1; }

mode=${1:-}
[[ -z $mode || $mode == --kod ]] || die "noma'lum parametr: $mode"
[[ -z $(git status --porcelain) ]] || die "commit qilinmagan o'zgarish bor, avval commit qiling"
out=${OUT_DIR:-$HOME/Desktop}/videograf-server${mode:+-kod}.tar.gz

tmp=$(mktemp -d)
stopped=
finish() {
    status=$?
    rm -rf "$tmp"
    if [[ $status -ne 0 && -n $stopped ]]; then
        echo "Yig'ilmadi, bot shu kompyuterda qayta yoqilyapti" >&2
        docker compose start bot worker
    fi
}
trap finish EXIT

(   # kodni konteynerdagi foydalanuvchi ham o'qiy olishi kerak, maxfiy fayllar esa 077 bilan qoladi
    umask 022
    mkdir "$tmp/videograf-bot"
    git archive HEAD | tar -x -C "$tmp/videograf-bot"
)

if [[ -z $mode ]]; then
    [[ -f .env ]] || die ".env topilmadi"
    docker compose up -d --wait postgres
    stopped=1
    docker compose stop bot worker
    move=$tmp/videograf-bot/kochirish
    mkdir "$move"
    cp .env "$move/env"
    run() { docker compose run --rm --no-deps -T "$@" </dev/null; }
    run bot python -m scripts.backup
    run bot sh -c 'cat "$(ls -t /app/data/backups/*.dump | head -1)"' > "$move/baza.dump"
    run bot sh -c 'cd /app/data && tar -cf - $(ls demo_*.json 2>/dev/null) --files-from=/dev/null' > "$move/demo.tar"
    docker compose run --rm --no-deps -T -v "$PWD/scripts/counts.py:/app/scripts/counts.py:ro" bot \
        python -m scripts.counts </dev/null > "$move/sonlar.txt"
    [[ $(head -c 5 "$move/baza.dump") == PGDMP ]] || die "baza nusxasi olinmadi"
    [[ -s $move/sonlar.txt ]] || die "yozuvlar soni olinmadi"
fi

COPYFILE_DISABLE=1 tar --no-xattrs -czf "$out" -C "$tmp" videograf-bot
echo
echo "Tayyor: $out"
if [[ -z $mode ]]; then
    echo "Faylda API kalitlar va mijozlar ma'lumoti bor: Telegram'da yoki GitHub'da yubormang."
    echo "Bu kompyuterdagi bot to'xtatildi. Fikringizdan qaytsangiz: docker compose start bot worker"
fi
