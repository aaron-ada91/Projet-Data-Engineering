import os

import redis


class RedisSeenStore:

    def __init__(self, url=None):

        self.url = url or os.getenv(
            "REDIS_URL",
            "redis://127.0.0.1:6379/0",
        )

        self.client = redis.Redis.from_url(
            self.url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
        )

    def ping(self):
        return self.client.ping()

    def get_key(self, source):
        return f"crawl:seen:{source}"

    def is_seen(self, source, url):
        return bool(
            self.client.sismember(self.get_key(source), url)
        )

    def mark_seen(self, source, url):
        return bool(
            self.client.sadd(self.get_key(source), url)
        )

    def count(self, source):
        return self.client.scard(self.get_key(source))

    def close(self):
        self.client.close()
