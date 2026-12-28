# Чужая работа внутри

| Проект | Автор, лицензия | Коммит | Что взяли |
|---|---|---|---|
| [ai-employees](https://github.com/markfulton/ai-employees) | Mark Fulton, MIT | [`a565e40`](https://github.com/markfulton/ai-employees/tree/a565e404afb3789ee6b9046798f4b53835f34661) | Устройство сотрудника: своя папка, окно вместо точного времени, одна работа за день, файл `PAUSED`, журнал `runlog.jsonl` и названия статусов, задание launchd, наём командой. `scripts/guard.mjs` и `scripts/runlog.mjs` переписаны на Python, лежат в `morning_analyst/workplace.py`. Порядок README. Тексты, картинки, имя и логотип не брали |
| [commerce-agents](https://github.com/anthropics/commerce-agents) | Anthropic, Apache-2.0 | [`fdb88e3`](https://github.com/anthropics/commerce-agents/tree/fdb88e34c4e414671fc87a5df2018ebe3bf1e81d/merchant-agent/managed-agents/scheduled-digest) | Вид сводки `scheduled-digest`: важное первым, у записи заголовок с числом, цена вопроса и следующее действие, непрочитанное названо прямо. Код не копировали |
| [marketplaces-mcp-ru](https://github.com/ilyautov/marketplaces-mcp-ru) 0.10.0 | Ilya Utov, MIT | `a963de5` | Доступ к кабинетам. Ставится как зависимость, в репозитории его кода нет |
| [Nunito](https://github.com/googlefonts/nunito), [Inter](https://github.com/rsms/inter), [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) | авторы шрифтов, OFL 1.1 | | Шрифты на картинках README, [откуда картинки](docs/SOURCES.md) |

Расчёт падения и список разрешённых вызовов берём из нашего [wb-ozon-seller-analyst](https://github.com/mpdata-dev/wb-ozon-seller-analyst): программа скачивает его при найме на закреплённом коммите. Чужие методы в нём перечислены в [его THIRD_PARTY.md](https://github.com/mpdata-dev/wb-ozon-seller-analyst/blob/main/THIRD_PARTY.md).
