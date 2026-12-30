"""Navigate and export a closed article backup, then restore it with Django."""
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase

DATABASE = Path("articles.db")
DATES = tuple(datetime(2005, month, day, hour, tzinfo=timezone.utc)
              for month, day, hour in ((7, 26, 0), (7, 27, 0), (7, 27, 0), (7, 28, 0),
                                       (8, 1, 9), (8, 1, 8), (7, 27, 0)))


def install(root):
    # Import Django's actual models from the hash-checked source distribution
    # without running its test harness, migrations or test database setup.
    app = root / "lookup"
    app.mkdir()
    (app / "__init__.py").touch()
    with tarfile.open(root / "django-6.0.11.tar.gz") as archive:
        with archive.extractfile("django-6.0.11/tests/lookup/models.py") as source:
            (app / "models.py").write_bytes(source.read())


def setup(driver):
    import django
    from django.conf import settings

    engine = {"sqlite": "django.db.backends.sqlite3", "sqlite+rattlesql": "rattlesql.django"}[driver]
    settings.configure(DATABASES={"default": {"ENGINE": engine, "NAME": str(DATABASE.absolute())}},
                       INSTALLED_APPS=["lookup"], USE_TZ=True, TIME_ZONE="UTC")
    django.setup()


def create_database():
    setup("sqlite")
    from django.db import connection
    from lookup.models import Article, Author

    assert not DATABASE.exists()
    with connection.schema_editor() as editor:
        editor.create_model(Author)
        editor.create_model(Article)


def seed():
    create_database()
    from django.db import connection
    from lookup.models import Article, Author

    # IDs, dates and relationships from lookup.LookupTests.test_get_next_previous_by.
    Author.objects.create(name="Author 1", alias="a1", bio="x" * 4001)
    # Either unescaped wildcard would include the second author's bio.
    Author.objects.create(name="Author 2", alias="a2", bio="50xx_ or 50%X")
    Author.objects.create(name="Author 3", bio="50%_off")
    for i, date in enumerate(DATES, 1):
        Article.objects.create(headline=f"Article {i}", pub_date=date, author_id=1 if i <= 4 else 2, slug=f"a{i}")
    connection.close()


def check_publications():
    from django.db.models import Count, Max
    from lookup.models import Author

    totals = Author.objects.values("pk").annotate(
        articles=Count("article"), latest=Max("article__pub_date")
    ).order_by("pk")
    assert list(totals.values_list("pk", "articles", "latest")) == [
        (1, 4, DATES[3]), (2, 3, DATES[4]), (3, 0, None),
    ]


def dump():
    from django.core.management import call_command

    output = StringIO()
    call_command("dumpdata", "lookup.Author", "lookup.Article", stdout=output)
    fixture = output.getvalue()
    assert [(row["model"], row["pk"]) for row in json.loads(fixture)] == [
        ("lookup.author", i) for i in range(1, 4)
    ] + [("lookup.article", i) for i in range(1, 8)]
    return fixture


def restore(fixture):
    """Use only the exported JSON in a fresh directory and SQLite process."""
    create_database()
    from django.core.management import call_command
    from django.db import connection
    from lookup.models import Article

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "articles.json"
        path.write_text(fixture, encoding="utf-8")
        call_command("loaddata", str(path), verbosity=0)
    authors = Article.objects.order_by("pk").values_list("author__name", flat=True)
    assert list(authors) == ["Author 1"] * 4 + ["Author 2"] * 3
    check_publications()
    assert dump() == fixture
    connection.close()


def check_read_only():
    from django.db import NotSupportedError, OperationalError, connection, transaction
    from lookup.models import Article

    expect = TestCase().assertRaises
    with expect(NotSupportedError):
        Article.objects.filter(pk=1).update(headline="Should never be saved")
    with expect(NotSupportedError):
        with transaction.atomic():
            raise AssertionError("snapshot cannot enter a transaction")
    with expect(NotSupportedError):
        connection.schema_editor()
    with expect(NotSupportedError):
        connection.commit()
    # Use disposable copies so neither the backup nor its directory is modified.
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "copy.db"
        other = connection.copy()
        other.settings_dict["NAME"] = str(path)
        with expect(OperationalError):
            other.ensure_connection()
        assert not path.exists()
        path.write_bytes(DATABASE.read_bytes())
        for suffix in ("-journal", "-wal"):
            sidecar = path.with_suffix(".db" + suffix)
            sidecar.touch()
            with expect(OperationalError):
                other.ensure_connection()
            sidecar.unlink()
        other.ensure_connection()
        other.close()
        assert path.read_bytes() == DATABASE.read_bytes()


def read(driver):
    setup(driver)
    from django.db import connection
    from django.db.models import Exists, OuterRef
    from lookup.models import Article, Author

    count = 0

    def observe(execute, sql, params, many, context):
        nonlocal count
        assert sql.split()[0] == "SELECT" and not many
        if driver == "sqlite+rattlesql":
            import rattlesql
            assert isinstance(context["connection"].connection, rattlesql.Connection)
            assert isinstance(context["cursor"].cursor, rattlesql.Cursor)
        count += 1
        return execute(sql, params, many, context)

    def check(article):
        i = article.pk
        assert type(i) is int and 1 <= i <= len(DATES)
        assert type(article.pub_date) is datetime and article.pub_date == DATES[i - 1]
        assert article.pub_date.tzinfo == timezone.utc
        assert article.headline == f"Article {i}" and article.slug == f"a{i}"
        assert type(article.author_id) is int and article.author_id == (1 if i <= 4 else 2)
        return i

    def adjacent(method):
        try:
            return check(method())
        except Article.DoesNotExist:
            return None

    with connection.execute_wrapper(observe):
        articles = list(Article.objects.order_by("id"))
        assert [check(a) for a in articles] == [1, 2, 3, 4, 5, 6, 7]
        forward = [adjacent(a.get_next_by_pub_date) for a in articles]
        reverse = [adjacent(a.get_previous_by_pub_date) for a in articles]
        assert forward == [2, 3, 7, 6, None, 5, 4]
        assert reverse == [None, 1, 2, 7, 6, 4, 3]
        filtered = check(articles[1].get_next_by_pub_date(headline__endswith="6"))
        assert filtered == 6
        empty = Author.objects.get(bio__contains="50%_")
        assert empty.pk == 3 and empty.alias is None
        related = Article.objects.filter(author_id=OuterRef("pk"))
        unpublished = list(Author.objects.filter(~Exists(related)).values_list("pk", flat=True))
        assert unpublished == [3]
        check_publications()
        fixture = dump()
    assert count == 21
    if driver == "sqlite+rattlesql":
        check_read_only()
    connection.close()
    return dict(reads=count, forward=forward, reverse=reverse, filtered=filtered,
                unpublished=unpublished, fixture=fixture)
