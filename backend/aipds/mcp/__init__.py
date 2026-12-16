"""MCP document-snapshot import.

The backend is the MCP client; the Discovery agent never sees an MCP server. A user picks
documents from a connected server, the backend fetches them with that user's own OAuth token,
and stores them through the regular upload path, so they are cited like any uploaded file.
"""
