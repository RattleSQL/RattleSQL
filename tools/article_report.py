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
# Tags in primary key order, articles in Django's model order (newest, then headline).
TAG_GROUPS = [("Science", [3, 7, 1]), ("Arts", [5, 3, 7]), ("Weather", [5, 4]), ("Archive", [])]
# Article 4 has only Weather, while article 6 has no tags at all.
PAGE_TAGS = [(3, ["Arts", "Science"]), (7, ["Arts", "Science"]), (4, []), (6, [])]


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
    from lookup.models import Article, Author, Tag

    assert not DATABASE.exists()
    with connection.schema_editor() as editor:
        editor.create_model(Author)
        editor.create_model(Article)
        editor.create_model(Tag)  # Django creates the join table too.


def seed():
    create_database()
    from django.db import connection
    from lookup.models import Article, Author, Tag

    # IDs, dates and relationships from lookup.LookupTests.test_get_next_previous_by.
    Author.objects.create(name="Author 1", alias="a1", bio="x" * 4001)
    # Either unescaped wildcard would include the second author's bio.
    Author.objects.create(name="Author 2", alias="a2", bio="50xx_ or 50%X")
    Author.objects.create(name="Author 3", bio="50%_off")
    for i, date in enumerate(DATES, 1):
        Article.objects.create(headline=f"Article {i}", pub_date=date, author_id=1 if i <= 4 else 2, slug=f"a{i}")
    # Tags span both authors. Two articles and one tag have no links.
    for name, ids in (("Science", [7, 1, 3]), ("Arts", [3, 5, 7]), ("Weather", [4, 5]), ("Archive", [])):
        Tag.objects.create(name=name).articles.add(*ids)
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


def check_tags():
    from lookup.models import Article, Tag

    # Follow the join table in both directions, keeping empty groups.
    articles = Article.objects.order_by("pk", "tag__name").values_list("pk", "tag__name")
    assert list(articles) == [
        (1, "Science"), (2, None), (3, "Arts"), (3, "Science"), (4, "Weather"),
        (5, "Arts"), (5, "Weather"), (6, None), (7, "Arts"), (7, "Science"),
    ]
    tags = Tag.objects.order_by("pk", "-articles__pub_date", "articles__headline")
    assert list(tags.values_list("name", "articles__pk")) == [
        ("Science", 3), ("Science", 7), ("Science", 1), ("Arts", 5), ("Arts", 3),
        ("Arts", 7), ("Weather", 5), ("Weather", 4), ("Archive", None),
    ]


def article_page():
    from lookup.models import Article

    # Articles 2, 3 and 7 share a date. Offset one must skip only article 2.
    return Article.objects.filter(pub_date__gte=DATES[1]).order_by("pub_date", "pk")[1:5]


def visible_tags(tags):
    return tags.exclude(name="Weather").order_by("name", "pk")


def dump():
    from django.core.management import call_command

    output = StringIO()
    call_command("dumpdata", "lookup.Author", "lookup.Article", "lookup.Tag", stdout=output)
    fixture = output.getvalue()
    rows = json.loads(fixture)
    assert [(row["model"], row["pk"]) for row in rows] == [
        ("lookup.author", i) for i in range(1, 4)
    ] + [("lookup.article", i) for i in range(1, 8)] + [("lookup.tag", i) for i in range(1, 5)]
    # The automatic join table is serialized as article IDs in model order.
    tags = [row["fields"] for row in rows if row["model"] == "lookup.tag"]
    assert [(tag["name"], tag["articles"]) for tag in tags] == TAG_GROUPS
    return fixture


def restore(fixture):
    """Use only the exported JSON in a fresh directory and SQLite process."""
    create_database()
    from django.core.management import call_command
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from lookup.models import Article

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "articles.json"
        path.write_text(fixture, encoding="utf-8")
        call_command("loaddata", str(path), verbosity=0)
    authors = Article.objects.order_by("pk").values_list("author__name", flat=True)
    assert list(authors) == ["Author 1"] * 4 + ["Author 2"] * 3
    check_publications()
    check_tags()
    assert dump() == fixture
    # Repeat the filtered page on the restored SQLite database without
    # prefetching. Each pass issues a fresh query per article.
    with CaptureQueriesContext(connection) as queries:
        page = list(article_page())
        for _ in range(2):
            assert [(a.pk, [t.name for t in visible_tags(a.tag_set)]) for a in page] == PAGE_TAGS
    assert len(queries) == 9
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
    from django.db.models import Exists, OuterRef, Prefetch
    from lookup.models import Article, Author, Tag

    columns = []

    def observe(execute, sql, params, many, context):
        assert sql.split()[0] == "SELECT" and not many
        if driver == "sqlite+rattlesql":
            import rattlesql
            assert isinstance(context["connection"].connection, rattlesql.Connection)
            assert isinstance(context["cursor"].cursor, rattlesql.Cursor)
        result = execute(sql, params, many, context)
        columns.append(tuple(field[0] for field in context["cursor"].description))
        return result

    def check(article):
        i = article.pk
        assert type(i) is int and 1 <= i <= len(DATES)
        assert type(article.pub_date) is datetime and article.pub_date == DATES[i - 1]
        assert article.pub_date.tzinfo == timezone.utc
        assert article.headline == f"Article {i}" and article.slug == f"a{i}"
        assert type(article.author_id) is int and article.author_id == (1 if i <= 4 else 2)
        return i

    def groups(tags):
        return [(tag.name, [check(a) for a in tag.articles.all()]) for tag in tags]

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
        check_tags()

        # Fetch the four tags and all eight links in two SELECTs. Traversing
        # even the empty relation twice must use the prefetched objects.
        before = len(columns)
        tags = list(Tag.objects.order_by("pk").prefetch_related("articles"))
        assert columns[before:] == [
            ("id", "name"),
            ("_prefetch_related_val_tag_id", "id", "headline", "pub_date", "author_id", "slug"),
        ]
        prefetched = groups(tags)
        assert prefetched == TAG_GROUPS
        assert groups(tags) == prefetched
        assert len(columns) == before + 2
        # Reverse the relation on a page of articles. Give the filtered
        # subset its own attribute so tag_set still means every tag.
        before = len(columns)
        selection = Prefetch("tag_set", queryset=visible_tags(Tag.objects), to_attr="visible_tags")
        page = list(article_page().prefetch_related(selection))
        assert columns[before:] == [
            ("id", "headline", "pub_date", "author_id", "slug"),
            ("_prefetch_related_val_article_id", "id", "name"),
        ]
        for _ in range(2):
            page_tags = [(check(a), [t.name for t in a.visible_tags]) for a in page]
            assert page_tags == PAGE_TAGS
        assert len(columns) == before + 2
        fixture = dump()
    assert len(columns) == 32
    if driver == "sqlite+rattlesql":
        check_read_only()
    connection.close()
    return dict(reads=len(columns), forward=forward, reverse=reverse, filtered=filtered,
                unpublished=unpublished, prefetched=prefetched, page_tags=page_tags, fixture=fixture)
