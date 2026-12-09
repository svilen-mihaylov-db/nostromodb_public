from typing import Any
from mcp.server.fastmcp import FastMCP
from pathlib import Path

import asyncio
import json
import logging
import click
import subprocess

SERVER_INSTRUCTIONS = """
Instructions for using NostromoDB:
* End each query with a semicolon.
* Use 240s timeout as some of the queries may take longer than the default timeout.
* Distinguishing features:
    * Nostromodb is schemaless. In order to create a table (or a temporary table) simply use "create table t" or "create temporary table t", without supplying a schema.
    * Fields need to be fully qualified (e.g. table.field) if two or more tables or views are present.
    * Insert-values statement inserts jsons like this: "insert into T values ({'a': 0}, {'b': 1});"
    * NostromoDB is case-sensitive when comparing strings (including using "Like"). Apply "lower" or "upper" functions for case-insensitive operations.
    * Use "LIKE '%keyword%' to search for a keyword instead of "LIKE '%(keyword)'".
    * Use '%' to compute integer modulus.
    * Use the "hash" function which takes a single parameter to compute the hash of a field.
    * Use "year" function to extract a year from a string date field.
    * Do not use aliases which may be SQL keywords, such as "by", "group", etc. Use "by_1" as alias for example.
    * You can use stddev_pop(), stddev_samp(), var_pop() and var_samp() aggregation functions.
* Not currently supported:
    * Indexes.
    * Window functions.
"""

logger = logging.getLogger("mcp_server_nostromodb")
logging.basicConfig(level=logging.INFO, format="[nostromodb] %(levelname)s - %(message)s")

@click.command()
@click.option(
    "--db_path",
    default="",
    help="(Default: '') Path to local NostromoDB database file. Empty if the database is temporary."
)
@click.option(
    "--read_only",
    is_flag=True,
    help="Enable write access to the database. Note: In-memory databases are always writable.",
)
@click.option(
    "--use_docker",
    is_flag=True,
    help="If true, use nostromodb docker image, otherwise use local installation (via .deb package)",
)
def main(db_path: str, read_only: bool, use_docker: bool):
    # Initialize and run the server
    mcp = FastMCP(name="mcp-server-nostromodb")
    execution_lock = asyncio.Lock()

    if use_docker:
        common_options = ['docker', 'run', '--ulimit', 'nofile=65535:65535']
        if db_path:
            common_options.extend(['-v', str(Path(db_path).parent)+':/db'])
        common_options.append('svilenmihaylov/nostromodb')
        if db_path:
            common_options.extend(["--db_path", "/db/"+str(Path(db_path).name)])
    else:
        common_options = ["nostromodb"]
        if db_path:
            common_options.extend(["--db_path", db_path])

    common_options.append("--json_output")

    if read_only:
        common_options.append("--read_only")
    print("Started server with options: ", common_options)

    @mcp.tool()
    async def execute_query_tool(sql: str) -> str:
        """
           Execute a SQL query on the NostromoDB database.

           Args:
               sql: SQL query to execute (NostromoDB SQL dialect)

           Returns:
               JSON string with query results

           Instructions for using NostromoDB:
               * Run queries one at a time.
               * End each query with a semicolon.
               * Use 240s timeout as some of the queries may take longer than the default timeout.
               * Specific features of NostromoDB:
                   ** Nostromodb is schemaless. In order to create a table (or a temporary table) simply use "create table t" or "create temporary table t", without supplying a schema.
                   ** Fields need to be fully qualified (e.g. table.field) if two or more tables or views are present.
                   ** Insert-values statement inserts jsons like this: "insert into T values ({'a': 0}, {'b': 1});"
                   ** NostromoDB is case-sensitive when comparing strings (including using "Like"). Apply "lower" or "upper" functions for case-insensitive operations.
                   ** Use "LIKE '%keyword%' to search for a keyword instead of "LIKE '%(keyword)'".
                   ** Use '%' to compute integer modulus.
                   ** Use the "hash" function which takes a single parameter to compute the hash of a field.
                   ** Use "year" function to extract a year from a string date field.
                   ** Do not use aliases which may be SQL keywords, such as "by", "group", etc. Use "by_1" as alias for example.
                   ** You can use stddev_pop(), stddev_samp(), var_pop() and var_samp() aggregation functions.
               * NostromoDB does not currently support:
                   ** Indexes.
                   ** Window functions.
           """

        options = common_options.copy()
        options.extend(["--c", sql])
        #print("Running sql query with", options)

        async with execution_lock:
            result = subprocess.run(options, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            return result.stdout

    @mcp.tool()
    async def list_tables_tool() -> str:
        """
            List all tables in the current database with their comments.
        """

        options = common_options.copy()
        options.extend(["--c", "pragma show_tables();"])
        #print("Listing tables with", options)

        async with execution_lock:
            result = subprocess.run(options, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            return result.stdout

    @mcp.tool()
    async def list_columns_tool(table: str) -> str:
        """
        List all columns of a table or view with their types and comments.
        """

        options = common_options.copy()
        options.extend(["--c", f"select concat_arr(*, '.') from unpack(pragma_approx_columns('{table}'));"])
        #print("Listing columns with", options)

        async with execution_lock:
            result = subprocess.run(options, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            return result.stdout

    mcp.run(transport="stdio")

if __name__ == "__main__":
    main()