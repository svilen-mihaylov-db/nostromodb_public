from typing import Any
from mcp.server.fastmcp import FastMCP
from pathlib import Path

import concurrent.futures
import asyncio
import json
import logging
import click
import subprocess

logger = logging.getLogger("mcp_server_nostromodb")
logging.basicConfig(
    level=logging.INFO,
    format="[nostromodb] %(levelname)s - %(message)s",
)
future = None

@click.command()
@click.option(
    "--db_path",
    default="",
    help="(Default: '') Path to local NostromoDB database file. Empty if the database "
         "is temporary.",
)
@click.option(
    "--read_only",
    is_flag=True,
    help="Enable write access to the database. Note: In-memory databases are always "
         "writable.",
)
@click.option(
    "--use_docker",
    is_flag=True,
    help="If true, use nostromodb docker image, otherwise use local installation (via "
         ".deb package)",
)
def main(db_path: str, read_only: bool, use_docker: bool):
    # Initialize and run the server
    mcp = FastMCP(name="mcp-server-nostromodb")

    execution_lock = asyncio.Lock()
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

    if use_docker:
        options = ['docker', 'run', '--ulimit', 'nofile=65535:65535']
        if db_path:
            options.extend(['-v', str(Path(db_path).parent) + ':/db'])
        options.append('svilenmihaylov/nostromodb')
        if db_path:
            options.extend(["--db_path", "/db/" + str(Path(db_path).name)])
    else:
        options = ["nostromodb"]
        if db_path:
            options.extend(["--db_path", db_path])

    options.append("--json_output")
    options.append("--quiet")

    proc = subprocess.Popen(
        options,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    if read_only:
        options.append("--read_only")
    logger.info("Started server")

    @mcp.tool()
    async def submit_query_tool(sql: str) -> str:
        """
           Submits a query in the NostromoDB SQL dialect for execution.

           Args:
               sql: SQL query to submit.

           Returns:
               JSON string with query results, or a message to start polling using
               the poll_for_results_tool tool if the
            query is taking more than 3 minutes.

           Instructions for using NostromoDB:
               * Use 240s timeout as some of the queries may take longer than the
               default timeout.
               * Issue queries one at a time. End each query needs to end with a
               semicolon.
               * The database is read-only with regard to regular (non-temporary)
               tables.
               * Nostromodb is schemaless. Use "create table t" or "create temporary
               table t" to create a table without supplying a schema.
               * Fields need to be fully qualified (e.g. table.field) if two or more
               tables, table aliases, or CTEs are present.
               * Insert-values statement inserts jsons like this: "insert into T
               values ({'a': 0}, {'b': 1});"
               * NostromoDB is case-sensitive when comparing strings (including using
               "Like"). Apply "lower" or "upper" functions for case-insensitive
               operations.
               * Use "LIKE '%keyword%' to search for a keyword instead of "LIKE '%(
               keyword)'".
               * Use '%' to compute integer modulus.
               * Use the "hash" function which takes a single parameter to compute
               the hash of a field.
               * Use "year" function to extract a year from a string date field.
               * Do not use aliases which may be SQL keywords, such as "by", "group",
               etc. Use "by_1" as alias for example.
               * You can use stddev_pop(), stddev_samp(), var_pop() and var_samp()
               aggregation functions.
               * Not currently supported:
                   ** Indexes.
                   ** Window functions.
           """

        global future
        logger.info("Submitting query: " + sql)

        async with execution_lock:
            if future is not None:
                return "Error: another query is already running!"

            proc.stdin.write(sql + "\n")
            proc.stdin.flush()

            future = executor.submit(
                lambda: proc.stdout.readline().strip(),
            )
            try:
                # Wait for up to 3 minutes.
                result = future.result(timeout=180)
                future = None
                return result
            except TimeoutError:
                return ("The query is still running. Continue polling using the "
                        "poll_for_results_tool() tool.")

    @mcp.tool()
    async def poll_for_results_tool() -> str:
        """
            Returns results of a previously submitted query.

            Args:
                None

            Returns:
                JSON string with query results if the query has finished,
                or a message to continue polling.
        """

        global future
        logger.info("Polling query results")

        async with execution_lock:
            if future is None:
                return "No query submitted."
            try:
                # Wait for up to 3 minutes.
                result = future.result(timeout=180)
                future = None
                return result
            except TimeoutError:
                return ("The query is still running. Continue polling using the "
                        "poll_for_results_tool() tool.")

    @mcp.tool()
    async def list_tables_tool() -> str:
        """
            List all tables in the current database.
        """

        logger.info("Listing tables")

        async with execution_lock:
            proc.stdin.write("pragma show_tables();\n")
            proc.stdin.flush()

            logger.info("Waiting for response...")
            return proc.stdout.readline().strip()

    @mcp.tool()
    async def list_columns_tool(table: str) -> str:
        """
            List all columns of a table.
        """

        logger.info("Listing columns")

        async with execution_lock:
            proc.stdin.write(
                f"select concat_arr(*, '.') from unpack(pragma_approx_columns('"
                f"{table}'));\n",
            )
            proc.stdin.flush()

            logger.info("Waiting for response...")
            return proc.stdout.readline().strip()

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
