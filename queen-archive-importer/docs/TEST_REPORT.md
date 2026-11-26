# Действително изпълнени проверки — 0.1.0

Дата: 16 октомври 2026 г.

**Резултат: 90 passed, 0 failed, 0 skipped; 11.47 s; exit code 0.**

Машинният отчет е [test-results.xml](test-results.xml). Няма използвани
потребителски архивни файлове — само временни папки, синтетични медийни
файлове и създадени за тестовете SQLite схеми.

## Среда

| Компонент | Реално използвана версия |
| --- | --- |
| OS | Linux 6.18.44 x86_64, glibc 2.39 |
| Python | 3.12.14 |
| Qt / PySide6 | 6.12.0; `QT_QPA_PLATFORM=offscreen` |
| Mutagen | 1.48.1 |
| SQLite | 3.53.1 |
| Pytest | 9.1.1 |
| Ruff | 0.17.1 |
| FFmpeg | 6.1.1-3ubuntu5; само за синтетични fixtures |

Изпълнена команда, след инсталация на проекта:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest -q --junitxml=docs/test-results.xml
```

Изходът от завършилия процес:

```text
........................................................................ [ 80%]
..................                                                       [100%]
90 passed in 11.47s
```

Синтетичният форматен корпус включва WAV, MP3, FLAC, M4A, audio MP4, Ogg
Vorbis, Opus и AIFF. За всеки от тези осем варианта са изпълнени както
read / write / clear / encoded-payload сравнение, така и staging, tag edit,
publish и проверка през файловото ядро. Това не е изчерпателен корпус от
всички възможни чужди енкодери или повредени файлове.

## Покритие на основните изисквания

| Изискване | Изпълнени проверки |
| --- | --- |
| Директории и рекурсия | Read-only traversal, extension / glob filters, вложени папки, symlinks |
| Класификация | Аудио, видео, изображения, PDF, other; MP4 audio handler inspection |
| Извличане и запис на метаданни | Осем контейнерни варианта; тагове, track / disc totals и изчистване |
| Запазване на несвързана информация | ID3 custom TXXX и APIC запазени; artwork extraction проверено |
| Имена и папки | Числово форматиране, optional групи, липсващи полета, Unicode, extensionless assets |
| Ограничения за пътища | Излизане извън корена, device имена, забранени символи, UTF-8 / UTF-16 дължини |
| SHA-256 | Очакван digest, промяна по време на четене, изходни хешове |
| Точни / възможни дубликати | SHA-256 evidence, изпълнител / заглавие / продължителност, разграничени статуси |
| Конфликти | Две планирани цели, уникални имена, цел създадена непосредствено преди publish |
| Dry run | Непроменени файлове и mtime; несъздаден destination; 1000 файла в един план |
| Файлови операции | Copy, move, rename, metadata only, rollback и реално преместване към втори filesystem |
| Одобрение | Отказ без explicit approval; отделен DB enable / approval |
| Прекъсвания | Три отделни subprocess-а завършват чрез `os._exit(97)` без cleanup на приложението |
| Моменти на процесния crash | След staging; след publish; след source unlink; последващ restart / recover / rollback |
| Непълен rollback | Не се превръща в нов import retry; изрично повторение на rollback |
| Недостъпни файлове | Симулиран PermissionError; записана грешка и блокирано изпълнение |
| Откази при I/O | Симулиран disk-full partial copy, отказ на publish primitive, отказ на atomic replace |
| Аудиоинтегритет | Тихо повредени staged аудиоданни се отхвърлят; оригиналът остава проверим |
| Външни промени | Променен source / destination; rollback не премахва променен изход |
| SQLite mapping | Съществуваща схема, UNIQUE, required columns, безопасни типове и непознати полета |
| DB failure / retry | Истинска foreign-key грешка и rollback на транзакцията; последващ успешен retry |
| DB идемпотентност | Commit преди локален sync status; повторение без дублиране; TEXT size affinity |
| Отделни архивни обекти | Изрична foreign-key константа към тестова entities таблица |
| Отмяна | Частично scan; batch от 40 move операции с cancel и успешно довършване на останалите |
| Persistence | Настройки, профили, restart history, неподдържана версия, отказ от чужда DB |
| Работни директории | Destination symlink и backup symlink се отхвърлят; няма запис извън корена |
| Qt end-to-end | Сканиране, ръчно поле, invalidation, нов preview, approval, тагове, история след рестарт |
| Qt DB end-to-end | Schema inspection, mapping widgets, read-only preview, одобрено синхронизиране |
| Qt взаимодействия | Filter, checkbox selection, missing provenance и отменен scan, блокиращ execution |

Реалният cross-filesystem тест използва отделния Linux `/dev/shm` filesystem
и проверява различни device IDs. Това не е тест на Windows устройства или NAS.
Permission / disk-full / antivirus-like отказите са fault injection, не
действително повреден или запълнен носител. Forced process exit не симулира
изчезване на захранване или нарушени гаранции на драйвер.

## Открити и коригирани дефекти

- Vorbis comment контейнерите не приемат dict-style `pop(key, default)`;
  заменено е с поддържано изтриване, проверено през всички приложими формати.
- Празно разширение блокираше extensionless активи; добавено е правилно
  поведение и регресионна проверка.
- Ограничение само по Python символи допускаше твърде дълги Unicode имена;
  проверяват се UTF-16 units и UTF-8 bytes, със запазено разширение.
- Прекъснат rollback можеше да се възприеме като непубликуван импорт;
  състоянието вече остава rollback work и се проверява отделно.
- Vorbis number/total и label aliases можеха да възстановят изчистена стойност;
  targeted alias handling има отделна регресионна проверка.
- SQLite affinity можеше да наруши идемпотентността на числова стойност в
  TEXT колона; нормализираните стойности се пазят още в DB прегледа.
- При един ранен пълен тестов процес имаше Qt teardown crash след отчетени
  assertions. Добавено е присъединяване на native worker thread и изрично
  освобождаване на тестовите widgets. Финалният пълен run излиза с код 0.

## Други изпълнени проверки

- `ruff check src tests tools desktop_entry.py`: **All checks passed**.
- `ruff format --check src tests tools desktop_entry.py`: всички файлове
  отговарят на форматирането след финалното форматиране.
- Editable installation чрез `pip install -e '.[test]'`: успешна.
- Wheel build чрез `pip wheel --no-deps . --wheel-dir dist`: успешен.
- Wheel инсталация в отделна target директория и Qt `--smoke-test`: успешни,
  с вече наличните зависимости в тестовата Python среда.
- Синтетичният demo helper е изпълнен. CLI scan с конфигурацията и CSV
  обработи 6 файла: 4 готови, 2 изискващи duplicate review, без изпълнение.
- Qt прозорците за обзор и работно пространство са визуално прегледани
  чрез локални offscreen изображения. Това не е нативен Windows visual QA.

## Неизпълнени проверки и граници

- Windows 10/11, `.bat` launchers, PyInstaller Windows build и `.exe` на чиста
  машина не могат да бъдат изпълнени в тази Linux среда.
- Нативният Windows rename branch, NTFS / FAT / exFAT, Windows ACLs,
  дълги пътища, действително заключване от antivirus и мрежови shares не са
  проверени тук. Unix hard-link branch е реално упражнен.
- Няма power-cut тест, отказ на физически диск, злонамерени concurrent
  directory swaps или тест на недоверена / повредена SQLite библиотека.
- Няма реален потребителски архив, acoustic matching, online lookup,
  PostgreSQL / MySQL, artwork replacement или сложна multi-table sync.
- Няма изчерпателни tests за всеки възможен ID3 frame, duplicate comment,
  многозначен таг или container timing структура.

Критичните изпълнени проверки минават; резултатът е runnable MVP с ясно
определени граници, а не обща гаранция за production readiness.
