#!/usr/bin/env bash
# Usage: measure/examples.sh PYTHON MAIN_CHECKOUT FIX_CHECKOUT
# Runs both commands on both shipped examples from each checkout and compares
# what they print. Everything is written under a new temporary folder.
main() {
  local py=$1 old=$2 new=$3 out e k side dir
  out=$(mktemp -d) || return 1
  mkdir "$out/home"
  # One worker: with more, their warnings reach the log in any order.
  export OPTIMIZE_WORKERS=1
  for e in minimal-two-adult single-run-two-adult; do
    for side in old new; do
      dir=$old; [ "$side" = new ] && dir=$new
      cd "$dir" || return 1
      HOME=$out/home "$py" -B optimize.py --input "examples/lifedraft/$e/input.json" > "$out/$side.$e.optimize" 2>&1
      echo "$side $e optimize exit $?"
      HOME=$out/home "$py" -B simulate.py --input "examples/lifedraft/$e/input.json" --mc 1 > "$out/$side.$e.compare" 2>&1
      echo "$side $e compare exit $?"
    done
    for k in optimize compare; do
      # Only object addresses and each checkout's own path may differ.
      sed -E "s/0x[0-9a-f]+/0x/g; s#$old#REPO#g" "$out/old.$e.$k" > "$out/a"
      sed -E "s/0x[0-9a-f]+/0x/g; s#$new#REPO#g" "$out/new.$e.$k" > "$out/b"
      if cmp -s "$out/a" "$out/b"; then echo "$e $k IDENTICAL, $(wc -l < "$out/a") lines"
      else echo "$e $k DIFFERENT"; diff "$out/a" "$out/b" | head -40; fi
    done
  done
  echo "outputs in $out"
}
main "$@"; exit
