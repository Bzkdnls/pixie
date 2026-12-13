"""Pixie kezdeti séma.

Felhasználók, követés, posztok több képpel (CLIP-beágyazással), hashtagek, kedvelések,
mentések, hozzászólások, privát üzenetek, auth.
"""

from alembic import op

revision = "0001"
down_revision = None

SCHEMA = r"""
CREATE TABLE users (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  -- 3-30 karakter: betű, szám, '_' és '.', ponttal nem kezdődhet / végződhet
  username      CITEXT NOT NULL UNIQUE
                CHECK (username ~ '^[A-Za-z0-9_][A-Za-z0-9._]{1,28}[A-Za-z0-9_]$'),
  email         CITEXT UNIQUE,
  password_hash TEXT NOT NULL,
  display_name  TEXT NOT NULL DEFAULT '' CHECK (length(display_name) <= 50),
  bio           TEXT NOT NULL DEFAULT '' CHECK (length(bio) <= 300),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX users_username_trgm ON users USING gin ((username::text) gin_trgm_ops);

CREATE TABLE avatars (
  user_id    BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  mime_type  TEXT NOT NULL,
  data       BYTEA NOT NULL,
  sha256     TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE avatars ALTER COLUMN data SET STORAGE EXTERNAL;

CREATE TABLE follows (
  follower_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  followee_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (follower_id, followee_id),
  CHECK (follower_id <> followee_id)
);
CREATE INDEX follows_followee ON follows (followee_id, follower_id);

CREATE TABLE posts (
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  author_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  caption       TEXT NOT NULL DEFAULT '' CHECK (length(caption) <= 2200),
  like_count    INT NOT NULL DEFAULT 0 CHECK (like_count >= 0),
  comment_count INT NOT NULL DEFAULT 0 CHECK (comment_count >= 0),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX posts_author ON posts (author_id, id DESC);

-- egy poszthoz 1-10 kép; a CLIP-beágyazást a backend háttérfeladata tölti ki
CREATE TABLE post_images (
  id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  post_id        BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  position       SMALLINT NOT NULL CHECK (position BETWEEN 0 AND 9),
  mime_type      TEXT NOT NULL,
  width          INT NOT NULL CHECK (width > 0),
  height         INT NOT NULL CHECK (height > 0),
  data           BYTEA NOT NULL,
  thumb_mime     TEXT NOT NULL,
  thumb          BYTEA NOT NULL,
  sha256         TEXT NOT NULL,
  embedding      vector(512),
  embed_attempts SMALLINT NOT NULL DEFAULT 0,
  embedded_at    TIMESTAMPTZ,
  UNIQUE (post_id, position)
);
-- a képek már tömörítettek: a TOAST ne próbálja újratömöríteni
ALTER TABLE post_images ALTER COLUMN data SET STORAGE EXTERNAL;
ALTER TABLE post_images ALTER COLUMN thumb SET STORAGE EXTERNAL;
CREATE INDEX post_images_embedding ON post_images USING hnsw (embedding vector_cosine_ops);
CREATE INDEX post_images_pending ON post_images (id)
  WHERE embedding IS NULL;

-- kisbetűs alak (a backend normalizál); a keresés előtag szerint és hasonlóság szerint
CREATE TABLE hashtags (
  id  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tag TEXT NOT NULL UNIQUE CHECK (length(tag) BETWEEN 1 AND 64)
);
CREATE INDEX hashtags_prefix ON hashtags (tag text_pattern_ops);
CREATE INDEX hashtags_trgm ON hashtags USING gin (tag gin_trgm_ops);

CREATE TABLE post_hashtags (
  post_id    BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  hashtag_id BIGINT NOT NULL REFERENCES hashtags(id) ON DELETE CASCADE,
  PRIMARY KEY (post_id, hashtag_id)
);
CREATE INDEX post_hashtags_tag ON post_hashtags (hashtag_id, post_id DESC);

CREATE TABLE likes (
  user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  post_id    BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, post_id)
);
CREATE INDEX likes_post ON likes (post_id, created_at DESC);

CREATE TABLE saved_posts (
  user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  post_id    BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, post_id)
);
CREATE INDEX saved_posts_user ON saved_posts (user_id, created_at DESC, post_id DESC);

CREATE TABLE comments (
  id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  post_id    BIGINT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  author_id  BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body       TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 1000),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX comments_post ON comments (post_id, id);

-- privát üzenetek: a beszélgetés a (kisebb id, nagyobb id) felhasználópár
CREATE TABLE messages (
  id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sender_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  recipient_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body         TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  read_at      TIMESTAMPTZ,
  CHECK (sender_id <> recipient_id)
);
CREATE INDEX messages_pair ON messages
  (LEAST(sender_id, recipient_id), GREATEST(sender_id, recipient_id), id DESC);
CREATE INDEX messages_sender ON messages (sender_id, id DESC);
CREATE INDEX messages_recipient ON messages (recipient_id, id DESC);
CREATE INDEX messages_unread ON messages (recipient_id, sender_id) WHERE read_at IS NULL;

CREATE TABLE refresh_tokens (
  id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  family_id  TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ
);
CREATE INDEX refresh_tokens_family ON refresh_tokens (family_id);
CREATE INDEX refresh_tokens_expiry ON refresh_tokens (expires_at);

CREATE TABLE rate_limits (
  key          TEXT NOT NULL,
  window_start TIMESTAMPTZ NOT NULL,
  count        INT NOT NULL DEFAULT 0,
  PRIMARY KEY (key, window_start)
);
CREATE INDEX rate_limits_window ON rate_limits (window_start);

-- denormalizált számlálók (kedvelés, hozzászólás) triggerrel
CREATE FUNCTION bump_post_counter() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  delta INT := CASE WHEN TG_OP = 'INSERT' THEN 1 ELSE -1 END;
  pid BIGINT := CASE WHEN TG_OP = 'INSERT' THEN NEW.post_id ELSE OLD.post_id END;
BEGIN
  IF TG_TABLE_NAME = 'likes' THEN
    UPDATE posts SET like_count = like_count + delta WHERE id = pid;
  ELSE
    UPDATE posts SET comment_count = comment_count + delta WHERE id = pid;
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER likes_counter AFTER INSERT OR DELETE ON likes
  FOR EACH ROW EXECUTE FUNCTION bump_post_counter();
CREATE TRIGGER comments_counter AFTER INSERT OR DELETE ON comments
  FOR EACH ROW EXECUTE FUNCTION bump_post_counter();
"""

DROP = """
DROP TABLE IF EXISTS rate_limits, refresh_tokens, messages, comments, saved_posts, likes,
  post_hashtags, hashtags, post_images, posts, follows, avatars, users CASCADE;
DROP FUNCTION IF EXISTS bump_post_counter();
"""


def upgrade() -> None:
    op.execute(SCHEMA)


def downgrade() -> None:
    op.execute(DROP)
