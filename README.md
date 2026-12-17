# Холодна голова — автопостинг

Бот кожні 30 хвилин (GitHub Actions, безкоштовно):

1. публікує в Instagram і Threads пости з Notion «Контент-план», у яких **Статус = Готово** і настала **Дата публікації**;
2. сам малює слайди каруселі з поля «Слайди» (стиль «Холодної голови») і кладе їх у поле «Медіа»;
3. збирає нові коментарі в Notion «Коментарі»;
4. публікує відповіді зі статусом **Схвалено** (або одразу «Відповідь готова», якщо `AUTO_REPLY=1`);
5. оновлює статистику постів.

Claude пише контент і відповіді прямо в Notion, бот їх публікує.

## Налаштування (один раз, ~1 година)

### 1. GitHub
1. Створи **приватний** репозиторій, наприклад `holodna-autopost`.
2. Завантаж туди всі файли з цього архіву (разом із прихованою папкою `.github`).

### 2. Notion
1. Відкрий https://www.notion.so/profile/integrations → **New integration** → тип *Internal* → назва `Holodna bot` → збережи.
2. Скопіюй **Internal Integration Secret** — це `NOTION_TOKEN`.
3. Відкрий сторінку **«Холодна голова — автопостинг»** → `•••` → **Connections** → додай `Holodna bot`.

### 3. Meta (Instagram + Threads)
1. https://developers.facebook.com → **My Apps → Create app**.
2. Варіанти використання (use cases): вибери **Instagram API** (вхід через Instagram) і **Threads API**.
3. **Instagram:** у налаштуваннях Instagram API → *Generate access tokens* → **Add account** → увійди в `holodna.holova` → **Generate token**. Дозволи: `instagram_business_basic`, `instagram_business_content_publish`, `instagram_business_manage_comments`, `instagram_business_manage_insights`. Цей токен — `IG_TOKEN`.
4. **Threads:** у налаштуваннях Threads API → *Roles* → додай `holodna.holova` як **Threads Tester**. Потім у застосунку Threads: Налаштування → Обліковий запис → Дозволи вебсайтів → Запрошення → прийми. Далі в налаштуваннях Threads API згенеруй User Token з дозволами `threads_basic`, `threads_content_publish`, `threads_manage_replies`, `threads_read_replies`, `threads_manage_insights`.
5. Короткий токен Threads обміняй на довгий (60 днів), відкривши в браузері:
   `https://graph.threads.net/access_token?grant_type=th_exchange_token&client_secret=APP_SECRET&access_token=КОРОТКИЙ_ТОКЕН`
   (`APP_SECRET` — у налаштуваннях Threads API). Значення `access_token` з відповіді — це `THREADS_TOKEN`.

Назви кнопок у Meta інколи змінюються — якщо щось не збігається, скинь скрін Claude.

### 4. Секрети в GitHub
Репозиторій → **Settings → Secrets and variables → Actions**.

**Secrets:**
| Назва | Що це |
| --- | --- |
| `NOTION_TOKEN` | секрет інтеграції Notion |
| `IG_TOKEN` | токен Instagram |
| `THREADS_TOKEN` | довгий токен Threads |
| `GH_PAT` | fine-grained токен GitHub лише на цей репозиторій з правом *Secrets: Read and write* (для автооновлення токенів Meta) |

**Variables** (необов'язково):
| Назва | Значення |
| --- | --- |
| `AUTO_REPLY` | `1` — відповіді на коментарі публікуються без твого схвалення |
| `HANDLE` | нік на слайдах, за замовчуванням `@holodna.holova` |

### 5. Перевірка
1. **Actions → publish → Run workflow → mode: whoami**. У лозі мають з'явитися твої акаунти Instagram, Threads і «Notion: Контент-план — доступ є».
2. Додай у Notion тестовий пост: Платформа = Threads, Формат = Текст, Текст = будь-що, Дата публікації = зараз, Статус = Готово.
3. **Run workflow → run**. Пост з'явиться в Threads, а в Notion статус зміниться на «Опубліковано».

## Як заповнювати «Контент-план»
- **Формат = Текст** — тільки для Threads.
- **Формат = Карусель / Фото** — заповни «Слайди»: слайди розділяються рядком `---`, перший рядок слайда — заголовок, решта — текст. Перший слайд стає темною обкладинкою, останній — темним слайдом із закликом. Або поклади готові JPEG у «Медіа».
- **Текст** — підпис до поста (Instagram) або сам тред (Threads, до 500 символів).
- **Тема спільноти** — для Threads, наприклад `Бізнес`.
- Якщо щось пішло не так — статус стане «Помилка», а причина буде в полі «Помилка». Виправ і знову постав «Готово».

## Ліміти
- Приватний репозиторій: 2000 хв Actions на місяць безкоштовно; запуск раз на 30 хв використовує приблизно 1500. GitHub може запускати розклад із затримкою до 10–20 хвилин.
- Reels бот не публікує — тільки текст, фото й каруселі.
- Шрифти Unbounded та Inter — ліцензія SIL Open Font License.
