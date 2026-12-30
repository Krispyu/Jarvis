# Jarvis

Голосовой ввод для Windows. Зажми клавишу, скажи фразу, отпусти, и Jarvis напечатает её там, где стоит курсор.

![Настройки Jarvis](settings.png)

- Хорошо понимает русский, в том числе вперемешку с английским, и сам ставит знаки препинания
- Распознаёт речь прямо на твоём компьютере: голос никуда не отправляется
- Работает на обычном процессоре, видеокарта NVIDIA не нужна
- Вместо GigaAM можно выбрать Whisper: он докачивается в настройках, 510 МБ
- Словарь для ников и названий: «дедлок» станет «Deadlock»
- Семь пиксельных героев, которые слушают вместе с тобой

## Установка

[Скачать Jarvis-setup.exe](https://github.com/Krispyu/Jarvis/releases/latest/download/Jarvis-setup.exe) (246 МБ) и запустить. Нужна Windows 10 или 11, 64 бита.

Установщик не подписан, поэтому Windows может показать предупреждение: нажми «Подробнее», потом «Выполнить в любом случае».

По умолчанию клавиша записи правый Shift. Настройки открываются двойным щелчком по летучей мыши возле часов.

## Обновление

Настройки, вкладка «Система», кнопка «Обновить».

## На чём работает

Речь распознаёт [GigaAM v4](https://huggingface.co/ai-sage/GigaAM-v4) от Сбера (лицензия MIT) в [сборке ONNX](https://huggingface.co/istupakov/gigaam-v4-onnx) через [onnx-asr](https://github.com/istupakov/onnx-asr). Окна сделаны на [Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL).

По желанию: [Whisper small](https://huggingface.co/Systran/faster-whisper-small) (MIT) через [faster-whisper](https://github.com/SYSTRAN/faster-whisper).

## Код

Исходники лежат в папке [src](src): `jarvis` это сама программа на Python 3.12 и PySide6, `installer` собирает установщик.
