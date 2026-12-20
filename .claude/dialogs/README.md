# Dialog Archive

`/save-dialog` по явному запросу сохраняет доступные JSONL текущего проекта и обновляет `INDEX.md`. Из корня проекта можно вызвать скрипт напрямую.

```bash
bash scripts/save-dialogs.sh
bash scripts/save-dialogs.sh --note "тема архива"
bash scripts/save-dialogs.sh --session "$session_id"
```

Архив хранится в `.claude/dialogs/`. При `public` и `private-shared` файлы остаются локальными. При `private-solo` отдельно согласуй включение сырых диалогов в коммит после проверки содержимого.
