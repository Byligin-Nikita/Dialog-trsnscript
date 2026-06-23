# Dialog transcript

Транскрибация голосовых сообщений из экспортов Telegram Desktop в `.docx`.
Распознавание — [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
(модель `large-v3`, русский язык), вывод — [python-docx](https://python-docx.readthedocs.io/).

## Структура проекта

```
input/<папка>/result.json        # экспорт Telegram (JSON)
input/<папка>/voice_messages/*.ogg
output/<папка>.docx               # результат: один файл на папку
.cache/transcripts/*.txt          # кэш расшифровок (чтобы не распознавать заново)
scripts/                          # код
scripts/bin/ffmpeg.exe|ffprobe.exe# бинарники ffmpeg (локально, в репозиторий не входят)
```

> `input/`, `output/`, `.cache/` и `scripts/bin/` исключены из репозитория
> (`.gitignore`): это персональные данные, результаты работы и тяжёлые бинарники.

## Установка

```bash
pip install -r requirements.txt
```

Нужен **ffmpeg**. Положите `ffmpeg.exe` и `ffprobe.exe` в `scripts/bin/`
(скрипт сам добавит эту папку в `PATH`) либо обеспечьте `ffmpeg` в системном `PATH`.

## Использование

```bash
# все диалоги
python scripts/transcribe_dialogs.py

# только одну папку (по подстроке в имени)
python scripts/transcribe_dialogs.py --only dialog_9

# другая модель whisper
python scripts/transcribe_dialogs.py --model medium
```

### Как формируется результат

- **Имя файла = имя папки** (`dialog_9` → `output/dialog_9.docx`). Папки
  уникальны, поэтому диалоги не конфликтуют, даже если пересланы от одного автора.
- **Каждая реплика подписана своим автором** (поле `forwarded_from`, с запасным
  вариантом `from`). Единственное правило: автор `Maria` помечается как `Психолог`,
  остальные — под своим именем.
- Подряд идущие реплики одного автора объединяются в один блок.
- Расшифровки кэшируются в `.cache/transcripts/`, повторный запуск не
  распознаёт уже обработанное аудио.

## Скрипты

| Скрипт | Назначение |
|--------|------------|
| `scripts/transcribe_dialogs.py` | Основной: диалоги/монологи → `output/<папка>.docx` |
| `scripts/transcribe_razbors.py` | Разборы `Razbor_*` → `output/Разбор_<Имя>.docx` |
| `scripts/inspect_dialog.py` | Отладка: печать отправителей и текста сообщений |
