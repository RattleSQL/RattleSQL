export type Cell = null | bigint | number | string | Uint8Array;
export type Params = readonly (number | bigint | string | Uint8Array | null)[];
export type Result = { columns: string[], rows: Cell[][] };
export type Progress = { every: number, onProgress: (pages: number) => boolean | void };
export type RowHandler = (row: Cell[]) => boolean | void;
export type ColumnHandler = (names: string[]) => boolean | void;

export function query(path: string, sql: string, params?: Params): Result;
export function queryImage(image: Uint8Array, sql: string, params?: Params): Result;
export function visit(path: string, sql: string, onRow: RowHandler,
                      params?: Params, onColumns?: ColumnHandler, progress?: Progress): boolean;
export function visitImage(image: Uint8Array, sql: string, onRow: RowHandler,
                           params?: Params, onColumns?: ColumnHandler, progress?: Progress): boolean;
