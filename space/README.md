---
title: jevguard
emoji: 🛡️
colorFrom: blue
colorTo: gray
sdk: gradio
app_file: app.py
pinned: false
license: mit
short_description: Jailbreak & prompt-injection screening, local + Jev cascade
---

Demo for [jevguard](https://github.com/Debasishhh/jevguard). A local DeBERTa
classifier screens every prompt; only prompts it is unsure about are sent to
TypeSafe's Jev. Set the `TYPESAFE_API_KEY` Space secret to enable the Jev stage;
without it, uncertain prompts are reported as "needs Jev" instead.
