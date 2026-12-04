from typing import TypedDict


class Movie(TypedDict):
    title: str
    year: int


m: Movie = {"title": "Up", "year": 2009}
reveal_type(m["title"])  # R: str
m["year"] = 2010
m["year"] = "x"  # E: typeddict-item
m["rating"]  # E: typeddict-item
bad1: Movie = {"title": "Up"}  # E: typeddict-item
bad2: Movie = {"title": "Up", "year": "2009"}  # E: typeddict-item
bad3: Movie = {"title": "Up", "year": 2009, "extra": 1}  # E: typeddict-unknown-key
m2 = Movie(title="Cars", year=2006)
reveal_type(m2)  # R: Movie
Movie(title="Cars")  # E: typeddict-item


class Rated(Movie):
    stars: int


r: Rated = {"title": "x", "year": 1, "stars": 5}
mm: Movie = r


def year_of(x: Movie) -> int:
    return x["year"]


year_of(r)
