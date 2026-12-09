---
title: Use Reelfold from your phone
description: "Pair your phone with Reelfold on your computer to watch runs, answer questions, play finished videos and stop or restart a run, at home or away. End-to-end encrypted, nothing to install."
---

Your computer keeps doing all the work. Your phone is a remote for it: open it on the bus, on a trip or from the sofa to see how a run is going, answer what the app is waiting for, and watch a finished video.

## Pair a phone

1. On your computer, open **Settings › Phone** and turn on **Use Reelfold from your phone**.
2. Click **Add a phone**. A QR code appears.
3. Scan it with your phone's camera and open the link. The phone pairs in a second or two.
4. On iPhone, tap **Share › Add to Home Screen**; on Android, **Add to Home screen**. It then opens like an app.

The code works once and only for 5 minutes. Make a new one for each phone (up to 3).

## What the phone can do

- **Projects**: every project with its state (running, needs you, ready, failed) and a live progress bar.
- **Needs you**: approve what the app is waiting for with one tap, or say **Don't** to a list of edits. Questions that need a file, a recording or typing say **Open on your computer**.
- **Videos**: open a project and press play. Your computer makes a small preview (540p, at most 3 minutes) and sends it to the phone.
- **Stop** a running project, or **Try again** on one that stopped or failed.

Your computer shows a notification for each thing done from the phone.

## How it connects

Your computer and your phone each connect out to the Reelfold relay at `remote.reelfold.com`, and the relay passes messages between them. Nothing on your computer listens on a network port, so it works behind any router and on any network, including mobile data.

- Everything between the phone and your computer is **end-to-end encrypted** (AES-256-GCM, with a key the two make when you scan the code). The relay cannot read your project names, questions, videos or commands.
- The relay keeps no messages and no request logs. It only counts bytes per computer per day, to keep the service free.
- Your computer only answers a short list of requests from a phone: list projects and questions, answer a question, stop or restart a run, and a clip's cover and preview. A phone cannot delete, edit, publish or read other files.
- **Remove** a phone in Settings › Phone at any time. Turning the switch off closes the connection.

The relay is open source (`apps/relay` in the repository). To run your own, deploy it to your Cloudflare account and put its address in **Settings › Phone › Advanced › Relay address**.

## If it does not connect

- **Your computer is offline** on the phone: open Reelfold on the computer and check that Settings › Phone says **Ready for your phone**. A computer that is asleep cannot answer.
- **This phone was removed**: pair it again with a new code.
- **Preview limit reached for today**: the daily relay allowance for this computer is used up; open the video on your computer.
