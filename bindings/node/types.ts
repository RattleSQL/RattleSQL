import { Cell, Result, query, queryImage, visit, visitImage } from "rattlesql";

const statement = "SELECT * FROM t WHERE id=?";
const bytes = new Uint8Array();
const result: Result = query("snapshot.db", statement, [1]);
const cell: Cell = queryImage(bytes, statement, [1n]).rows[0][0];
const valid: boolean = visit("snapshot.db", statement, row => row[0] !== cell, [1n]);
visitImage(bytes, statement, () => valid, [1n], names => names.length === result.columns.length);
// @ts-expect-error A byte image needs the image API.
query(bytes, statement);
queryImage(bytes, "SELECT id FROM t WHERE s=? LIMIT ?", ["雪", 1]);
queryImage(bytes, "SELECT id FROM t WHERE b=?", [bytes]);
queryImage(bytes, statement, [null]);
// @ts-expect-error Booleans have no implicit integer conversion.
query("snapshot.db", statement, [true]);
// @ts-expect-error Callback cancellation is synchronous.
visit("snapshot.db", statement, async () => false);
visitImage(bytes, statement, () => true, [1n], undefined, { every: 32, onProgress: pages => pages < 1024 });
// @ts-expect-error A progress callback must be synchronous.
visit("snapshot.db", statement, () => true, [1n], undefined, { every: 1, onProgress: async () => true });
