# Вклад

1. Форк → ветка → PR с коротким описанием изменения и тестами.
2. Перед отправкой:

```bash
python3 -m py_compile checker/*.py receiver/*.py tests/*.py
python3 -m unittest tests/test_public.py -v
bash scripts/verify-checksums.sh
```

3. Не добавляйте в код конкретные IP, домены, ключи и личные пути: всё
   инфраструктурное — через переменные окружения (`WL_*`).
4. Стиль — стандартный Python без внешних зависимостей; комментарии и
   docstring на русском/английском допустимы.
5. Если меняете формат `wl_links.txt`/JSON — обновите `docs/ARCHITECTURE.md`,
   `wl_freshness_probe.py` и тесты.

## Релизы

- После изменений пересчитайте `scripts/CHECKSUMS.sha256`:
  `bash scripts/update-checksums.sh`.
- Запись в `CHANGELOG.md` обязательна.
