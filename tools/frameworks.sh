#!/usr/bin/env bash
# Let real tools create real databases, then compare every table with SQLite. Optional and online.
#   tools/frameworks.sh FOLDER          needs Python with venv, Node, npm, PHP, Composer and Ruby
#   python3 tools/frameworks.py FOLDER main=.local/rattlesql [v0.2.1=PATH]
# Each tool runs on its own, so one that is missing leaves the others alone.
set -uo pipefail
mkdir -p "${1:?folder for the databases}"
out=$(cd "$1" && pwd)
work=$(mktemp -d)
cd "$work"
export HOME=$work COMPOSER_ALLOW_SUPERUSER=1

(
    set -e
    python3 -m venv v && . v/bin/activate
    pip -q install django wagtail 'django-allauth[socialaccount]' django-celery-beat django-celery-results \
        djangorestframework sqlalchemy peewee optuna
    django-admin startproject site1
    cd site1
    python - <<'PY'
path = "site1/settings.py"
text = open(path).read()
apps = """django.contrib.sites django.contrib.redirects django.contrib.flatpages rest_framework
rest_framework.authtoken django_celery_beat django_celery_results allauth allauth.account
allauth.socialaccount taggit modelcluster wagtail.contrib.forms wagtail.contrib.redirects wagtail.embeds
wagtail.sites wagtail.users wagtail.snippets wagtail.documents wagtail.images wagtail.search wagtail.admin
wagtail""".split()
text = text.replace("INSTALLED_APPS = [", "INSTALLED_APPS = [" + "".join(repr(a) + "," for a in apps))
text = text.replace("MIDDLEWARE = [", "MIDDLEWARE = ['allauth.account.middleware.AccountMiddleware',")
open(path, "w").write(text + "\nSITE_ID = 1\nWAGTAIL_SITE_NAME = 'x'\nWAGTAILADMIN_BASE_URL = 'http://x'\n")
PY
    python manage.py migrate -v0
    python manage.py shell -v0 -c "from django.contrib.auth.models import User; User.objects.create_superuser('ada','a@x.io','pw')"
    cp db.sqlite3 "$out/django-wagtail.db"
    cd ..
    OUT="$out" python - <<'PY'
import datetime, decimal, enum, os, uuid
from sqlalchemy import *
from sqlalchemy.orm import DeclarativeBase, Session, mapped_column

OUT = os.environ["OUT"]
class Base(DeclarativeBase): pass
class Kind(enum.Enum): a = 1; b = 2
class User(Base):
    __tablename__ = "user"
    id = mapped_column(Integer, primary_key=True)
    email = mapped_column(String(80), unique=True)
    active = mapped_column(Boolean, default=True)
    joined = mapped_column(DateTime, server_default=func.now())
    day, clock = mapped_column(Date), mapped_column(Time)
    price, ratio = mapped_column(Numeric(10, 2)), mapped_column(Float)
    kind, ref, body = mapped_column(Enum(Kind)), mapped_column(Uuid), mapped_column(JSON)
    span, raw = mapped_column(Interval), mapped_column(LargeBinary)
    big = mapped_column(BigInteger, server_default="0")
    small = mapped_column(SmallInteger, CheckConstraint("small > 0"))
class Post(Base):
    __tablename__ = "post"
    id = mapped_column(Integer, primary_key=True)
    owner = mapped_column(ForeignKey("user.id", ondelete="CASCADE", deferrable=True, initially="DEFERRED"))
    title = mapped_column(Unicode(100), index=True)
engine = create_engine(f"sqlite:///{OUT}/sqlalchemy.db")
Base.metadata.create_all(engine)
with Session(engine) as session:
    for i in range(5):
        session.add(User(email=f"{i}@x", day=datetime.date(2026, 1, 1), clock=datetime.time(3), price=decimal.Decimal("2.50"),
                         ratio=i / 2, kind=Kind.a, ref=uuid.uuid4(), body={"a": i}, span=datetime.timedelta(1), raw=b"\0\1", small=i + 1))
        session.flush()
        session.add(Post(owner=i + 1, title=f"t{i}"))
    session.commit()

import peewee as pw
db = pw.SqliteDatabase(f"{OUT}/peewee.db")
class Item(pw.Model):
    name = pw.CharField(unique=True)
    done = pw.BooleanField(default=False)
    at = pw.DateTimeField(default=datetime.datetime.now)
    price, ref = pw.DecimalField(null=True), pw.UUIDField(null=True)
    class Meta: database = db
class Note(pw.Model):
    item = pw.ForeignKeyField(Item, on_delete="CASCADE")
    body = pw.TextField(default="")
    class Meta: database = db
db.create_tables([Item, Note])
Note.create(item=Item.create(name="a"))

import optuna
optuna.logging.disable_default_handler()
optuna.create_study(storage=f"sqlite:///{OUT}/optuna.db").optimize(lambda t: t.suggest_float("x", 0, 1), n_trials=5)
PY
) || echo "Python tools stopped early" >&2

(
    set -e
    mkdir js && cd js && npm init -y > /dev/null && npm i --silent sequelize sqlite3
    OUT="$out" node - <<'JS'
const {Sequelize, DataTypes: T} = require('sequelize');
(async () => {
  const s = new Sequelize({dialect: 'sqlite', storage: process.env.OUT + '/sequelize.db', logging: false});
  const User = s.define('User', {name: {type: T.STRING, unique: true}, ok: {type: T.BOOLEAN, defaultValue: false}, n: T.INTEGER,
    p: T.DECIMAL(10, 2), d: T.DATE, o: T.DATEONLY, u: {type: T.UUID, defaultValue: T.UUIDV4}, j: T.JSON, f: T.DOUBLE, big: T.BIGINT});
  const Post = s.define('Post', {t: T.TEXT});
  User.hasMany(Post, {onDelete: 'CASCADE'});
  await s.sync();
  const u = await User.create({name: 'a', n: 3, p: 2.5, d: new Date(), o: '2026-01-01', j: {a: 1}, f: .5, big: 9});
  await Post.create({t: 'x', UserId: u.id});
})();
JS
) || echo "Sequelize stopped early" >&2

(
    set -e
    composer create-project --no-interaction -q laravel/laravel php && cd php
    touch database/database.sqlite
    php artisan migrate --force -q
    php artisan tinker --execute="App\\Models\\User::factory()->count(3)->create();" > /dev/null
    cp database/database.sqlite "$out/laravel.db"
) || echo "Laravel stopped early" >&2

(
    set -e
    export GEM_HOME=$work/gems PATH=$work/gems/bin:$PATH
    gem install --silent --no-document rails sqlite3
    rails new r1 --skip-git --skip-javascript --skip-docker --skip-kamal --skip-ci --quiet && cd r1
    bin/rails g model Post title:string body:text published:boolean score:float price:decimal views:integer \
        meta:json day:date -q > /dev/null
    bin/rails action_text:install -q > /dev/null
    bin/rails db:prepare > /dev/null
    bin/rails runner 'Post.create!(title: "a", published: true, score: 1.5, price: 2, views: 3, meta: {a: 1}, day: Date.today)'
    cp storage/development.sqlite3 "$out/rails.db"
) || echo "Rails stopped early" >&2
rm -rf "$work"
ls "$out"
