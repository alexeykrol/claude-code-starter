# Claude Code Starter v6.4.2

[![Version](https://img.shields.io/badge/version-v6.4.2-2563eb)](https://github.com/alexeykrol/claude-code-starter)
[![Status](https://img.shields.io/badge/status-active-16a34a)](https://github.com/alexeykrol/claude-code-starter)
[![Installer](https://img.shields.io/badge/installer-single--file-f59e0b)](https://github.com/alexeykrol/claude-code-starter/releases/download/v6.4.2/init-project.sh)
[![Shell](https://img.shields.io/badge/shell-bash-111827?logo=gnubash)](https://www.gnu.org/software/bash/)
[![Git](https://img.shields.io/badge/git-required-f05032?logo=git&logoColor=white)](https://git-scm.com/)
[![Python](https://img.shields.io/badge/python3-required-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![Claude Code](https://img.shields.io/badge/Claude_Code-rules%2Bskills%2Bagents%2Bhooks-d97706)](https://www.anthropic.com/claude-code)

**[Текущий стабильный релиз v6.4.2](https://github.com/alexeykrol/claude-code-starter/releases/tag/v6.4.2)**

`Claude Code Starter` — это готовая управляющая среда для проектов, в которых основной рабочий агент — Claude Code.

Он нужен не для генерации приложения, а для того, чтобы быстро добавить в любой проект:
- понятный `CLAUDE.md` вместо мегадокумента;
- модульные `rules`, `skills`, `agents`, `hooks`;
- **двух-осевую проектную память** — контракты (`ARCHITECTURE.md`, `INVARIANTS.md`, `methodology/`) и state (`SNAPSHOT.md`, `BACKLOG.md`, `dialogs/`);
- **methodology layer** с лестницей зрелости (draft → pattern → mature → crystallized) для пайплайнов с автоматическими LLM-вызовами;
- **dialog preservation** — `/save-dialog` сохраняет JSONL выбранной сессии в локальном архиве;
- **оркестраторскую модель работы** — владелец остаётся продуктом над производством, агент сам поднимает и координирует воркеров;
- единый installer для нового, существующего и legacy-проекта;
- явный контроль над тем, что framework state делает с git-историей.

**Новое в v6.4.2:** точная версия видна в заголовке README. Ссылки ведут на установщик и страницу этого релиза. [Примечания к версии](release-notes/v6.4.2.md)

**В v6.4.1:** существующий проект задаёт профиль, режим доступа к репозиторию, пути к своим документам и список нужных файлов до миграции. Установщик сохраняет этот выбор и показывает план перед применением. `/start` сверяет состояние проекта с Git, `/finish` обновляет проверенные факты и ограничивает локальный коммит текущей задачей, а `/save-dialog` сохраняет диалог по запросу. [Примечания к версии](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.2/release-notes/v6.4.1.md)

**Новое в v6.3.0:** фреймворк переходит на **оркестраторскую модель**. Владелец — продукт/методолог **над** производством: даёт цель, границы полномочий, ревьюит результат и решает на стоп-точках. Агент — **оркестратор и главный девелопер**: сам режет работу на потоки, сам поднимает воркеров (субагенты / изолированные worktree / детерминированные workflows), интегрирует, независимо верифицирует и коммитит — не дёргая владельца на подтверждение каждого шага. Handoff эволюционирует из ручного «моста», который владелец переносил между сессиями, во внутренний **charter**, который оркестратор выдаёт воркерам; непрерывность контекста между сессиями держит **ограниченная двух-осевая память + тонкий указатель**, а не разрастающийся мегафайл. Модель поставляется как переносимый свод правил `orchestration-model.md` (принципы O1–O12), правила `autonomy`/`delegation` эволюционированы под неё, скилл `/handoff` теперь входит в поставку. См. [release-notes/v6.3.0.md](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.2/release-notes/v6.3.0.md).

**Новое в v6.2.1:** `/start` skill переписан — убран кэп «доложи 3-5 строк» (он читался моделью как потолок глубины, а не пол краткости), добавлен обязательный шаг **заземления карты в территорию** (git log + wc + grep против заявлений метафайлов), пометка «карта ≠ территория». В шапке `CLAUDE.md` — новая секция «Назначение этого файла» с **тремя видами ограничений** (действия / внимание / глубина): первые два — нормальны, кэп на глубину — структурный баг. В `validate-release.sh` — запрет на параллельный `ONBOARDING.md` (конституция только в `CLAUDE.md`). См. [release-notes/v6.2.1.md](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.2/release-notes/v6.2.1.md).

**Новое в v6.2.0:** восстановлены слои памяти `ARCHITECTURE.md` и `BACKLOG.md`, добавлены `INVARIANTS.md` и каталог `methodology/` с лестницей зрелости (draft → pattern → mature → crystallized). Добавлен механизм dialog preservation (`scripts/save-dialogs.sh`, skill `/save-dialog`, авто-сохранение при `/finish`).

**Новое в v6.0–6.1:** автоматическое определение типа проекта (code / content / hybrid). Контентные проекты — книги, курсы, базы знаний, документы, транскрипты — получают свой набор правил, навыков и агентов (writer, editor, content-reviewer). Опциональный глобальный слой `~/.claude/` с `/setup-project` skill. Установка без флагов: `bash init-project.sh` сам поймёт, где находится, и поставит подходящий слой.

## Зачем Это Нужно

Обычно при работе с агентом проект быстро расползается:
- инструкции живут в одном длинном `CLAUDE.md`;
- правила смешаны с контекстом проекта;
- старт нового проекта и миграция старого проекта делаются по-разному;
- агентная память теряется между сессиями;
- внутренние framework-файлы случайно попадают в shared/public git history.

`Claude Code Starter` решает эти проблемы:
- отделяет проектный паспорт от operational logic;
- даёт стандартную структуру `.claude/`;
- добавляет reusable workflows через `skills`;
- добавляет background guardrails через `hooks`;
- поддерживает single-file installation;
- вводит `repo_access`, чтобы память агента не утекала туда, где ей не место.

## Что Устанавливается В Проект

После установки в хост-проекте появляется такая база:

```text
.claude/
  rules/                # операционные правила (autonomy, delegation, dialog-preservation, ...)
                        #   autonomy + delegation несут оркестраторскую модель (v6.3.0+):
                        #   владелец над производством, агент сам поднимает воркеров
  skills/               # /start, /finish, /save-dialog, /testing, ...
  agents/               # researcher, implementer, reviewer (+ writer/editor для content)
  hooks/                # read-only напоминание PostCompact
  logs/                 # сессии, миграции, ошибки (gitignored)
  dialogs/              # архив JSONL сессий (по умолчанию gitignored)
  SNAPSHOT.md           # state: текущая точка работы
  BACKLOG.md            # state: Next / Soon / Later / Won't do
  ARCHITECTURE.md       # contract: карта системы
  INVARIANTS.md         # contract: жёсткие правила, нарушение = баг
  settings.json
methodology/            # contract: методологии для пайплайнов
  _HOW-THIS-GROWS.md
  templates/            # draft / pattern / mature / crystallized
  draft/ patterns/ mature/
  00-example-llm-as-component.md
scripts/
  framework-state-mode.sh
  switch-repo-access.sh
  save-dialogs.sh
CLAUDE.md
manifest.md
.gitignore
```

**Двух-осевая память** (см. CLAUDE.md секция «Слои памяти»):
- **Контракты — что должно быть** (медленно меняется): `ARCHITECTURE.md`, `INVARIANTS.md`, `methodology/`
- **State — что есть сейчас** (быстро меняется): `SNAPSHOT.md`, `BACKLOG.md`, `dialogs/`

Ключевые файлы:
- `CLAUDE.md` — паспорт проекта;
- `manifest.md` — `project_name`, `repo_access`, `project_type`, `content_type`;
- `.claude/SNAPSHOT.md` — что в работе прямо сейчас;
- `.claude/BACKLOG.md` — план: Next / Soon / Later / Won't do;
- `.claude/ARCHITECTURE.md` — карта модулей, контрактов, зависимостей;
- `.claude/INVARIANTS.md` — правила, нарушение которых — баг, не предпочтение;
- `.claude/dialogs/` — архив сессионных JSONL для последующего анализа;
- `methodology/` — методологии с лестницей зрелости (draft → pattern → mature → crystallized);
- `.claude/rules/`, `.claude/skills/`, `.claude/agents/`, `.claude/hooks/` — operational слой;
- `scripts/save-dialogs.sh` — идемпотентное сохранение JSONL сессии;
- `scripts/switch-repo-access.sh` — безопасное переключение между `private-solo`, `private-shared`, `public`.

## Требования

Обязательно:
- `bash`
- `git`
- Python 3.8 или новее для установки, миграции и отката
- Claude Code с поддержкой:
  - `.claude/rules/`
  - `.claude/skills/`
  - `.claude/agents/`
  - `.claude/hooks/`

Опционально:
- `node` / `npm`
- `pytest`
- `sqlite3`
- `psql`
- `supabase`

## Установка

### Первый учебный проект

1. Создай пустую папку и положи в неё [`init-project.sh` из релиза](https://github.com/alexeykrol/claude-code-starter/releases/download/v6.4.2/init-project.sh).
2. Выполни `bash init-project.sh --mode init --type code --name "My First Project"`. Чтобы сразу вести историю проекта, отдельно выполни `git init`.
3. Открой эту папку в Claude Code. Запусти `/start` и попроси агента добавить в README назначение учебного проекта и одну первую задачу.
4. Вызови `/finish`. Открой `.claude/SNAPSHOT.md`, посмотри состояние и следующий шаг. Сравни рабочий diff с задачей.

Снимок отвечает за проверенное состояние проекта, бэклог — за планы, архитектура и инварианты — за устройство и ограничения. Для этого упражнения достаточно локальных файлов.

### Вариант 1. Один файл

Возьми root installer `init-project.sh`, положи его в корень целевого проекта и запусти:

```bash
chmod +x init-project.sh
./init-project.sh
```

Пустая папка получает новый проект. Команда без параметров создаёт стандартный профиль `code`. Для нового контентного проекта выбери профиль явно:

```bash
bash init-project.sh --mode init --type content --content-type book
```

Доступны профили `code`, `content` и `hybrid`. Для профилей `content` и `hybrid` доступны типы `book`, `course`, `knowledge-base`, `documents`, `transcripts` и `mixed`. В папке с существующими файлами установщик переходит к миграции и читает политику проекта.

### Миграция существующего проекта

Подготовь JSON с решениями проекта. Пример ниже подходит для проекта, который хранит текущее состояние в `.claude/CURRENT.md`, очередь задач и архитектуру в `docs/`, а большинство навыков наследует. Пути должны существовать в целевом проекте.

```json
{
  "profile": "code",
  "repo_access": "private-solo",
  "documents": {
    "snapshot": ".claude/CURRENT.md",
    "backlog": "docs/ROADMAP.md",
    "architecture": "docs/ARCHITECTURE.md"
  },
  "install": [],
  "update_hooks": true
}
```

`install` перечисляет файлы пакета, которые проекту нужны локально, например `.claude/skills/start/SKILL.md`. Пустой список подходит, когда команды и правила уже доступны через наследование. Установщик оставляет существующие файлы вне этого списка в исходном виде. Значение `"standard"` явно включает стандартный набор проекта. Для отсутствующего стандартного документа укажи его роль и путь, затем включи этот файл в `install` или выбери набор `"standard"`. Пропущенные роли остаются без шаблона. Для `content` и `hybrid` задай `content_type`.

`update_hooks` включает обновление проектного хука сжатия и снятие распознанных старых регистраций. `retire_legacy` включает перенос точных устаревших команд и протоколов в архив. `remove_stock_permissions` убирает блок разрешений только при точном совпадении со старым шаблоном. Эти параметры по умолчанию выключены. Наследуемые команды остаются под контролем своей установки. Если они читают или пишут состояние, отдельно проверь их работу с выбранным каноническим путём.

Из корня проекта сравни предложенный план с фактическими правилами и путями. Для первой миграции передай подготовленный JSON через `--adopt`.

```bash
bash /absolute/path/to/claude-code-starter/init-project.sh --mode migrate --adopt /path/to/policy.json --dry-run
bash /absolute/path/to/claude-code-starter/init-project.sh --mode migrate --adopt /path/to/policy.json
bash /absolute/path/to/claude-code-starter/init-project.sh --mode migrate --dry-run
```

При применении выбранная политика сохраняется в `.claude/project-init.json`. Её также можно подготовить прямо по этому пути и выполнить миграцию без флага `--adopt`. Профиль установщика задан в политике. Существующее поле `project_type` в `manifest.md` сохраняет исходное значение. Если `repo_access` отсутствует, установщик записывает выбранное значение. При расхождении с существующим режимом миграция останавливается для явного решения. При осознанном изменении режима согласуй манифест и политику. Пути к существующим документам сохраняют настройки Git проекта. Для отката последней транзакции есть `--rollback --dry-run` и `--rollback`.

### Вариант 2. Из локального checkout

```bash
cd /path/to/your/project
bash /absolute/path/to/claude-code-starter/init-project.sh
```

### Вариант 3. Глобальный слой + skill `/setup-project`

Если хочешь, чтобы framework был доступен **в любой папке** без скачивания каждый раз — поставь его в `~/.claude/`:

```bash
bash /path/to/claude-code-starter/scripts/install-global.sh
```

Установщик сохраняет резервную копию затронутых глобальных файлов в `~/.claude/.backup-TIMESTAMP/`. Он добавляет недостающие правила, навыки и агентов, обновляет `/housekeeping` и `/setup-project` и объединяет дополнение к `CLAUDE.md`. Чтобы сначала увидеть план, добавь `--dry-run`.

```bash
mkdir my-new-project && cd my-new-project
# Открой Claude Code в этой папке и скажи:
# /setup-project   — или просто: «новый проект» / «поставь фреймворк»
```

Skill `/setup-project` найдёт исходники v6.4.2. Для пустой папки он запустит установщик с определением профиля, а для существующего проекта сначала проверит политику и покажет план миграции.

Откат: `bash scripts/install-global.sh --rollback`.

### Полезные параметры

```bash
./init-project.sh --name "My Project"
./init-project.sh --type content --content-type book
./init-project.sh --mode init
./init-project.sh --mode migrate --adopt /path/to/policy.json --dry-run
./init-project.sh --mode migrate
./init-project.sh --template /path/to/local/framework
./init-project.sh --rollback
```

Поддерживаются:
- `--name` — имя проекта для свежего bootstrap;
- `--type code|content|hybrid|auto` — override автодетекта типа проекта;
- `--content-type book|course|knowledge-base|documents|transcripts|mixed` — override автодетекта типа контента;
- `--mode init` — принудительный bootstrap;
- `--mode migrate` — обновление существующего проекта с выбранной политикой;
- `--adopt` — передать JSON с политикой миграции;
- `--dry-run` — план действий без записи проектных файлов;
- `--template` — использовать локальный checkout framework вместо download;
- `--rollback` — вернуть изменения последней транзакции установки или миграции;
- Для конфликта в существующем файле сначала проверь его актуальную версию, затем повтори обычную миграцию.

## Что Делать После Установки

1. Заполнить `CLAUDE.md` под конкретный проект.
2. Проверить `manifest.md`.
3. Если проект shared/public, переключить режим до первого коммита файлов фреймворка.

```bash
scripts/switch-repo-access.sh public --commit
```

или

```bash
scripts/switch-repo-access.sh private-shared --commit
```

4. Открыть проект в Claude Code и запустить `/start`.

## Repo Access

`repo_access` задаётся в `manifest.md`. При миграции значение должно совпадать с `repo_access` в политике. Если был вызван `scripts/switch-repo-access.sh`, укажи новый режим и в принятой политике перед следующей миграцией.

Режимы:
- `private-solo` — framework files можно хранить в git;
- `private-shared` — framework files должны оставаться локальными;
- `public` — framework files должны оставаться локальными.

Практический смысл:
- если репозиторий личный, можно хранить framework state в истории;
- если репозиторий общий или публичный, память агента не должна попадать в branch history.

Если framework state уже успел попасть в remote history, одного `.gitignore` недостаточно. Для таких случаев и существует `scripts/switch-repo-access.sh`.

## Как Устроен Этот Репозиторий

Публичный вход:
- [init-project.sh](init-project.sh) — единственный installer entrypoint

Внутренний payload:
- [scripts/init-project.sh](scripts/init-project.sh) — bootstrap payload
- [scripts/migrate.sh](scripts/migrate.sh) — migration payload
- [scripts/framework-state-mode.sh](scripts/framework-state-mode.sh) — логика `repo_access`
- [scripts/switch-repo-access.sh](scripts/switch-repo-access.sh) — safe mode switch

Документация:
- [CHANGELOG.md](CHANGELOG.md) — история версий и изменений
- [RELEASING.md](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.2/RELEASING.md) — как собирать и публиковать релиз
- [release-notes/v6.4.2.md](release-notes/v6.4.2.md) — notes для текущего release
- [release-notes/GITHUB_RELEASE_v6.4.2.md](release-notes/GITHUB_RELEASE_v6.4.2.md) — готовый body для GitHub Release

Архив:
- [archive/V4_ARCHIVE_NOTE.md](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.2/archive/V4_ARCHIVE_NOTE.md) — что именно сохранено от `v4`
- [archive/v4-working-tree](https://github.com/alexeykrol/claude-code-starter/tree/v6.4.2/archive/v4-working-tree) — архивное дерево `v4`

## Ограничения

1. `switch-repo-access.sh` не переписывает git history.
2. Standalone installer использует пакет соответствующего GitHub Release. Для офлайн-установки укажи распакованный пакет через `--template`.
3. Стандартный `PostCompact` напоминает вызвать `/start`. В проекте с политикой `/start` использует только настроенные пути документов.

## Быстрые Ссылки

- Скачать установщик: [init-project.sh](https://github.com/alexeykrol/claude-code-starter/releases/download/v6.4.2/init-project.sh)
- Прочитать историю версий: [CHANGELOG.md](CHANGELOG.md)
- Собрать release: [RELEASING.md](https://github.com/alexeykrol/claude-code-starter/blob/v6.4.2/RELEASING.md)
- Посмотреть notes текущего релиза: [release-notes/v6.4.2.md](release-notes/v6.4.2.md)
- Взять текст GitHub Release: [release-notes/GITHUB_RELEASE_v6.4.2.md](release-notes/GITHUB_RELEASE_v6.4.2.md)

## Эволюция версий

| Тема | v5 | v6.0–6.1 | v6.2.0 | v6.2.1 | v6.3.0 |
|------|----|----|------|--------|--------|
| Модель работы | агент-менеджер + субагенты | то же | то же | то же | **оркестраторская модель**: владелец над производством, агент сам поднимает воркеров (`orchestration-model.md`, O1–O12) |
| Роль владельца | даёт ТЗ, сам клеит сессии | то же | то же | то же | продукт/методолог: цель + границы + ревью + стоп-точки; поднятие воркеров и интеграция — у агента |
| Handoff / континуитет | нет | нет | SNAPSHOT + hooks | то же | `/handoff` в поставке; charter для воркеров; ограниченная память вместо мегафайла |
| Тип проекта | только code | code / content / hybrid с автодетектом | + явная двух-осевая модель памяти | то же | то же |
| Слои памяти | `SNAPSHOT.md` (всё в одном) | `SNAPSHOT.md` | `SNAPSHOT.md` + `BACKLOG.md` (state) + `ARCHITECTURE.md` + `INVARIANTS.md` (contracts) | то же | то же |
| Контентные проекты | нет | книги, курсы, KB, документы, транскрипты | + content-flavored memory layers | то же | то же |
| Methodology layer | нет | нет | `methodology/` с лестницей зрелости draft → pattern → mature → crystallized | + canonical draft про onboarding-cap | то же |
| Dialog preservation | TypeScript-стек в v4, выкинут в v5 | нет | bash-скрипт + `/save-dialog` skill + auto-save при `/finish` | то же | то же |
| `/start` skill | базовый | базовый | читает обе оси памяти | + grounding (git log/wc/grep против метафайлов), масштабируемый доклад, «карта ≠ территория» | то же |
| `CLAUDE.md` шапка | passport-only | passport-only | + «Слои памяти» | + «Назначение» с тремя видами ограничений (действия / внимание / глубина), кэп глубины запрещён | то же |
| `CLAUDE.md` при миграции | merge только `settings.json` hooks | полный аддитивный merge секций через Python helper | + документация двух-осевой памяти | то же | то же |
| Конфликты | overwrite или skip | детектятся, останавливают установку, пишут конкретное предложение | то же | то же | то же |
| Backup | нет | автоматический `.claude/backup-TIMESTAMP/` | + backup новых memory files | то же | то же |
| Откат | manual | `init-project.sh --rollback` | + восстанавливает новые memory files | то же | то же |
| Глобальный слой | нет | опциональный `~/.claude/` через `install-global.sh` | + глобальный `methodology/`, `/save-dialog` skill | то же | + `orchestration-model.md`, `/handoff` skill |
| Drift guards | нет | нет | нет | `validate-release.sh` проверяет README badge + release-notes link + script headers, запрещает `ONBOARDING.md` | то же |
| Шаблоны контента | нет | `chapter.md`, `lesson.md`, `transcript.md`, `article.md`, `document.md` | то же | то же | то же |

`v6.4.0` сохраняет модель v6.3 и обновляет проектные команды сессии, состав хуков, план миграции и откат.

`v6.4.1` сохраняет выбранную политику миграции и использует канонические документы существующего проекта.

Подробности по эволюции версий смотри в [CHANGELOG.md](CHANGELOG.md).
