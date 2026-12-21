---
name: setup-project
description: "Установить или обновить Claude Code Starter в текущем проекте по явному запросу."
disable-model-invocation: true
---

# Skill: Setup Project

1. Используй согласованные исходники версии 6.4.2. Проверь `framework-source-path`, затем `framework-source/` в каталоге настроек `${CLAUDE_CONFIG_DIR:-$HOME/.claude}`. В источнике должны быть `init-project.sh` и строка `VERSION = "6.4.2"` в `scripts/lib/project_transaction.py`. Если подходящего локального источника нет, используй тег `v6.4.2` официального репозитория `https://github.com/alexeykrol/claude-code-starter` в отдельном checkout.
2. Для пустого проекта запусти локальный установщик из его корня. Для существующего проекта найди согласованную политику `.claude/project-init.json` или подготовленный пользователем JSON. Сначала запусти `--mode migrate --dry-run`, добавив `--adopt` с внешним путём, когда он указан. При отсутствии политики покажи пример из README и помоги определить профиль, `repo_access`, пути документов и нужные файлы.

   ```bash
   bash "$FRAMEWORK_PATH/init-project.sh" --template "$FRAMEWORK_PATH" --mode migrate --adopt "$POLICY_PATH" --dry-run
   ```

   Если политика уже сохранена внутри проекта, опусти `--adopt "$POLICY_PATH"`. Перед применением сверь профиль, канонические документы и список файлов. Для нового проекта используй `--mode init`, при необходимости с `--type` и `--content-type`.
3. Проверь `manifest.md` и вывод установщика. Сообщи фактический тип проекта, изменения, путь к созданной резервной копии и обнаруженные конфликты.
