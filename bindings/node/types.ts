import { Cell, Result, query, queryImage, visit, visitImage } from "rattlesql";

const statement = "SELECT * FROM t WHERE id=?";
const bytes = new Uint8Array();
const result: Result = query("snapshot.db", statement, [1]);
const cell: Cell = queryImage(bytes, statement, [1n]).rows[0][0];
const valid: boolean = visit("snapshot.db", statement, row => row[0] !== cell, [1n]);
visitImage(bytes, statement, () => valid, [1n], names => names.length === result.columns.length);
// @ts-expect-error A byte image needs the image API.
query(bytes, statement);
// @ts-expect-error Parameters are integers.
query("snapshot.db", statement, ["128"]);
// @ts-expect-error Callback cancellation is synchronous.
visit("snapshot.db", statement, async () => false);
