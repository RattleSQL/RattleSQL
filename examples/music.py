"""Four screens on a closed Chinook snapshot. Run with the RattleSQL Python driver."""
import sys

from rattlesql import query

screens = {
    "artist search": (
        "SELECT ArtistId, Name FROM Artist WHERE Name LIKE ? ORDER BY Name, ArtistId LIMIT ? OFFSET ?",
        ["A%", 8, 0],
    ),
    "album tracks": (
        "SELECT t.TrackId AS id, t.Name AS title FROM Track AS t WHERE t.AlbumId = ? ORDER BY t.TrackId",
        [1],
    ),
    "playlist": (
        "SELECT t.TrackId, t.Name FROM PlaylistTrack p JOIN Track t ON t.TrackId = p.TrackId "
        "WHERE p.PlaylistId = ? ORDER BY t.TrackId LIMIT ?",
        [1, 8],
    ),
    "artist totals": (
        "SELECT r.ArtistId, r.Name, count(*) AS albums FROM Artist r JOIN Album a ON a.ArtistId = r.ArtistId "
        "GROUP BY r.ArtistId, r.Name ORDER BY albums DESC, r.ArtistId LIMIT ?",
        [10],
    ),
}


def browse(path, name):
    sql, params = screens[name]
    return query(path, sql, params)


if __name__ == "__main__":
    for name in screens:
        print(name)
        for row in browse(sys.argv[1], name):
            print(*row, sep="\t")
