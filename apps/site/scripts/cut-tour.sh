#!/usr/bin/env bash
# Cut only the already published demo recordings, in frames at 30 fps.
set -eu
cd "$(dirname "$0")/../public/media"
cut_demo() {
  base="tour-$lang-$1"
  ffmpeg -loglevel error -y -i "reelfold-demo-$lang.mp4" -filter_complex \
    "[0:v]trim=start_frame=$2:end_frame=$3,setpts=PTS-STARTPTS[a];[0:v]trim=start_frame=$4:end_frame=$5,setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1:a=0,scale=1440:810[v]" \
    -map '[v]' -an -c:v libx264 -crf 19 -pix_fmt yuv420p -movflags +faststart "$base.mp4"
  # The natural first frame is the cover. Check the decoded start of each cut.
  ffmpeg -loglevel error -y -i "$base.mp4" -frames:v 1 -q:v 2 "$base.jpg"
  ffmpeg -loglevel error -i "$base.mp4" -frames:v 2 -f framemd5 - | tail -2
}
for lang in en zh; do
  cut_demo batch 101 132 289 414
  cut_demo schedule 961 1075 1092 1200
done
lang=en; cut_demo edit 554 657 750 827
lang=zh; cut_demo edit 444 530 750 844
