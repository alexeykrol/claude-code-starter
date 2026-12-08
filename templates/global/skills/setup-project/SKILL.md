---
name: setup-project
description: "Установить или обновить Claude Code Starter в текущем проекте по явному запросу."
disable-model-invocation: true
---

# Skill: Setup Project

1. Используй исходники, явно указанные пользователем. Иначе проверь `framework-source-path`, затем `framework-source/` в каталоге настроек `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`. Убедись, что в найденном источнике есть `init-project.sh` и `scripts/lib/project_transaction.py`. При отсутствии источника используй отдельный локальный checkout тега `v6.4.0` официального репозитория `https://github.com/alexeykrol/claude-code-starter`.
2. Из корня целевого проекта запусти установщик с явным локальным источником.

   ```bash
   bash "$FRAMEWORK_PATH/init-project.sh" --template "$FRAMEWORK_PATH"
   ```

   Установщик определяет bootstrap или миграцию, а также `code`, `content` или `hybrid`. Используй `--type` и `--content-type`, если пользователь явно их задал.
3. Проверь `manifest.md` и вывод установщика. Сообщи фактический тип проекта, изменения, путь к созданной резервной копии и обнаруженные конфликты.
