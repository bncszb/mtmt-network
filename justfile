check:
    uv run ruff check . --fix
    uv run ty check .

merger:
    # sub-units (research groups) under each institute, so they count when picking people
    uv run mtmt-network institutes crawl 252 --db data/merger.sqlite

    # Anatomy: 2011–2015 vs 2016–2020
    uv run mtmt-network download --db data/merger.sqlite -i 10377 -i 10383 -i 16680 --from 2011 --to 2020 --type JournalArticle
    uv run mtmt-network download-authors --db data/merger.sqlite -u 10377 -u 10383 -u 16680 --from 2011 --to 2020 --type JournalArticle --list
    uv run mtmt-network download-authors --db data/merger.sqlite -u 10377 -u 10383 -u 16680 --from 2011 --to 2020 --type JournalArticle

    # Biochemistry: 2015–2019 vs 2020–2024
    uv run mtmt-network download --db data/merger.sqlite -i 10393 -i 10395 -i 21649 --from 2015 --to 2024 --type JournalArticle
    uv run mtmt-network download-authors --db data/merger.sqlite -u 10393 -u 10395 -u 21649 --from 2015 --to 2024 --type JournalArticle --list
    uv run mtmt-network download-authors --db data/merger.sqlite -u 10393 -u 10395 -u 21649 --from 2015 --to 2024 --type JournalArticle
