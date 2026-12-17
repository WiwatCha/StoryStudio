# Story Studio

แอปบน Mac (Apple Silicon) สำหรับทำคลิปเล่าเรื่องสั้นด้วยตัวละครหน้าเดิมทุกช็อต โดยใช้โมเดล AI ที่รันในเครื่องทั้งหมด ไม่ส่งข้อมูลออกไปข้างนอก

A Mac (Apple Silicon) app for making short story videos with the same character in every shot, using only AI models that run on your own machine.

## ขั้นตอน / Steps

1. ตัวละคร — ภาพอ้างอิง → character sheet / Character: references → character sheet
2. เรื่อง — LLM ในเครื่อง (LM Studio) แตกเรื่องเป็นช็อต / Story: a local LLM splits the story into shots
3. สตอรีบอร์ด — ภาพแต่ละช็อต (FLUX Klein / Z-Image, mflux) / Storyboard: a keyframe per shot
4. วิดีโอ — LTX-2.3 (MLX) / Video
5. เสียงพากย์ — VoxCPM2 (ค่าเริ่มต้น) หรือ Higgs TTS 3 (ไม่บังคับ) / Voice-over: VoxCPM2 by default, Higgs TTS 3 optional
6. ตัดต่อ — ffmpeg, ซับ, เพลง, ล้าง metadata / Edit: ffmpeg, subtitles, music, metadata stripping

## เริ่มใช้ / Getting started

- ต้องมี / Needs: macOS on Apple Silicon (tested on M1 Max 32 GB), `uv`, Node.js, `ffmpeg`, and the model folders listed in `config.example.json` (models are not included in this repository).
- คัดลอก `config.example.json` เป็น `config.json` แล้วแก้ path ให้ตรงเครื่อง / Copy `config.example.json` to `config.json` and set the paths.
- ดับเบิลคลิก `start.command` / Double-click `start.command`.
- ทดสอบ / Tests: `cd backend && uv run pytest` · `cd frontend && npm test`

## โมเดลและไลเซนส์ของโมเดล / Models and their licences

โมเดลไม่ได้รวมอยู่ใน repository นี้ แต่ละตัวมีไลเซนส์ของตัวเอง ให้อ่านก่อนใช้ Higgs TTS 3 ใช้ได้เฉพาะงานไม่เชิงพาณิชย์ และงานของครีเอเตอร์ที่ใส่เครดิต “Boson AI's Higgs Audio”; ห้ามใช้ในสินค้าหรือแอปที่ขายหรือแจก

Models are not part of this repository and each has its own licence. Higgs TTS 3 is research/non-commercial, with a creator grant that requires the credit “Boson AI's Higgs Audio”; it may not be used in a product or app sold or given to others.

## ลิขสิทธิ์ / Copyright

© 2026 WiwatCha. สงวนลิขสิทธิ์ทั้งหมด / All rights reserved.

ไม่อนุญาตให้คัดลอก แก้ไข หรือแจกจ่ายโค้ดนี้โดยไม่ได้รับอนุญาตเป็นลายลักษณ์อักษร
No permission is granted to copy, modify or distribute this code without written permission.
