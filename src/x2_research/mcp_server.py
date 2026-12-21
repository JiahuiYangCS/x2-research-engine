import argparse
import sys

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .workflows.general import SearchResult
from .engine import run_research as execute
from .schemas import Blueprint, BusinessRequest, ContentRequest, Manifest, ResearchRequest, ResearchResult


class ToolResult(ResearchResult):
    manifest: Manifest | None = None
    briefs: list[Blueprint] | None = None


def create_server(config=None, output_dir=None, port=8765):
    server = FastMCP("X2 Research Engine", host="127.0.0.1", port=port, json_response=True)
    annotations = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)

    def run(request, mock):
        # Remote responses contain data and bundle filenames, never local absolute paths.
        data = execute(request, mock=mock, config=config, output_dir=output_dir).payload()
        return (SearchResult if request.task_type == "search" else ToolResult).model_validate(data)

    @server.tool(annotations=annotations)
    def find_distributors(request: BusinessRequest, mock: bool = False) -> ToolResult:
        """Find public business distributors and role-based business contact emails. Live can use API quota."""
        return run(request, mock)

    @server.tool(annotations=annotations)
    def discover_content(request: ContentRequest, mock: bool = False) -> ToolResult:
        """Discover recent content and produce evidence-based briefs. Live can use API quota."""
        return run(request, mock)

    @server.tool(annotations=annotations)
    def run_research(request: ResearchRequest, mock: bool = False) -> ToolResult | SearchResult:
        """Execute business, content or general web search. For search, supply task_type=search and question. Mock is completely offline."""
        return run(request, mock)

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(prog="x2-research-mcp")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--config")
    parser.add_argument("--output-dir")
    args = parser.parse_args(argv)
    endpoint = f" at http://127.0.0.1:{args.port}/mcp" if args.transport == "streamable-http" else ""
    print(f"X2 Research Engine MCP running over {args.transport}{endpoint}", file=sys.stderr)
    create_server(args.config, args.output_dir, args.port).run(transport=args.transport)


if __name__ == "__main__":
    main()
