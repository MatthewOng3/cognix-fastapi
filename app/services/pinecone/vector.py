import os
import re
from typing import Any, Dict, List, Optional

from app.services.pinecone.pinecone import file_index
from app.services.pinecone.types import ChunkRecord, FileMetadata, FileRecord

_SYMBOL_START_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(function|class|interface|type|const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)",
)


def _detect_language(file_path: str) -> str:
    extension = os.path.splitext(file_path)[1].lower()
    return {
        ".ts": "typescript",
        ".tsx": "tsx",
        ".js": "javascript",
        ".jsx": "jsx",
        ".py": "python",
        ".css": "css",
        ".scss": "scss",
        ".html": "html",
        ".json": "json",
        ".sql": "sql",
        ".md": "markdown",
    }.get(extension, "text")


def _build_file_record(project_id: str, metadata: FileMetadata) -> FileRecord:
    file_path = metadata["file_path"]
    extension = os.path.splitext(file_path)[1].lower()
    return {
        "id": f"{project_id}_{file_path}",
        "record_type": "file",
        "project_id": project_id,
        "file_path": file_path,
        "embedding_text": (
            f"Path: {file_path}\n"
            f"Language: {_detect_language(file_path)}\n"
            f"Purpose: {metadata['purpose']}\n"
            f"Primary features: {', '.join(metadata['features'])}\n"
            f"Keywords: {', '.join(metadata['keywords'])}\n"
            f"Defined symbols: {', '.join(metadata['defined_symbols'])}\n"
            f"Dependencies: {', '.join(metadata['dependencies'])}\n"
        ),
        "purpose": metadata["purpose"],
        "features": metadata["features"],
        "keywords": metadata["keywords"],
        "defined_symbols": metadata["defined_symbols"],
        "dependencies": metadata["dependencies"],
        "language": _detect_language(file_path),
        "extension": extension,
    }


def _split_large_chunk(
    file_path: str,
    metadata: FileMetadata,
    chunk_lines: List[str],
    start_line: int,
    chunk_index_start: int,
    symbol: Optional[str],
    chunk_kind: str,
    max_lines: int = 80,
    overlap: int = 12,
) -> List[ChunkRecord]:
    # Keep long symbols retrievable by splitting them into overlapping windows
    # rather than truncating or embedding an oversized block as one vector.
    chunks: List[ChunkRecord] = []
    language = _detect_language(file_path)
    extension = os.path.splitext(file_path)[1].lower()

    if not chunk_lines:
        return chunks

    cursor = 0
    chunk_index = chunk_index_start
    while cursor < len(chunk_lines):
        window = chunk_lines[cursor: cursor + max_lines]
        if not window:
            break

        window_start = start_line + cursor
        window_end = window_start + len(window) - 1
        content = "\n".join(window).strip()
        if content:
            embedding_text = (
                f"File: {file_path}\n"
                f"Language: {language}\n"
                f"Purpose: {metadata['purpose']}\n"
                f"Features: {', '.join(metadata['features'])}\n"
                f"Keywords: {', '.join(metadata['keywords'])}\n"
                f"Symbol: {symbol or 'unknown'}\n"
                f"Chunk kind: {chunk_kind}\n"
                f"Lines: {window_start}-{window_end}\n"
                "Code:\n"
                f"{content}"
            )
            chunks.append(
                {
                    "id": f"{file_path}:{window_start}:{window_end}:{chunk_index}",
                    "record_type": "chunk",
                    "project_id": "",
                    "file_path": file_path,
                    "embedding_text": embedding_text,
                    "content": content,
                    "purpose": metadata["purpose"],
                    "features": metadata["features"],
                    "keywords": metadata["keywords"],
                    "defined_symbols": metadata["defined_symbols"],
                    "dependencies": metadata["dependencies"],
                    "chunk_index": chunk_index,
                    "chunk_kind": chunk_kind,
                    "start_line": window_start,
                    "end_line": window_end,
                    "language": language,
                    "extension": extension,
                    **({"symbol": symbol} if symbol else {}),
                }
            )
            chunk_index += 1

        if cursor + max_lines >= len(chunk_lines):
            break
        cursor += max_lines - overlap

    return chunks


def _build_chunk_records(project_id: str, metadata: FileMetadata, content: str) -> List[ChunkRecord]:
    file_path = metadata["file_path"]
    lines = content.splitlines()
    if not lines:
        print(f"[PINECONE][CHUNK_BUILD] Skipping empty file content for {file_path}")
        return []

    anchors: List[tuple[int, Optional[str], str]] = []
    for index, line in enumerate(lines):
        match = _SYMBOL_START_RE.match(line)
        if match:
            chunk_kind, symbol = match.groups()
            anchors.append((index, symbol, chunk_kind))

    segments: List[tuple[int, int, Optional[str], str]] = []
    if anchors:
        for anchor_index, (start_idx, symbol, chunk_kind) in enumerate(anchors):
            end_idx = anchors[anchor_index + 1][0] if anchor_index + 1 < len(anchors) else len(lines)
            segments.append((start_idx, end_idx, symbol, chunk_kind))
    else:
        segments.append((0, len(lines), None, "file_section"))

    chunk_records: List[ChunkRecord] = []
    chunk_index = 0
    for start_idx, end_idx, symbol, chunk_kind in segments:
        segment_lines = lines[start_idx:end_idx]
        while segment_lines and not "".join(segment_lines[:1]).strip():
            start_idx += 1
            segment_lines = segment_lines[1:]
        while segment_lines and not "".join(segment_lines[-1:]).strip():
            segment_lines = segment_lines[:-1]
            end_idx -= 1

        if not segment_lines:
            continue

        segment_start_line = start_idx + 1
        segment_text = "\n".join(segment_lines).strip()

        if len(segment_lines) < 6 and chunk_records:
            previous = chunk_records[-1]
            previous["content"] = f"{previous['content']}\n{segment_text}".strip()
            previous["end_line"] = end_idx
            previous["embedding_text"] = (
                f"File: {previous['file_path']}\n"
                f"Language: {previous.get('language', _detect_language(file_path))}\n"
                f"Purpose: {previous['purpose']}\n"
                f"Features: {', '.join(previous['features'])}\n"
                f"Keywords: {', '.join(previous['keywords'])}\n"
                f"Symbol: {previous.get('symbol', 'unknown')}\n"
                f"Chunk kind: {previous['chunk_kind']}\n"
                f"Lines: {previous['start_line']}-{previous['end_line']}\n"
                "Code:\n"
                f"{previous['content']}"
            )
            continue

        new_chunks = _split_large_chunk(
            file_path=file_path,
            metadata=metadata,
            chunk_lines=segment_lines,
            start_line=segment_start_line,
            chunk_index_start=chunk_index,
            symbol=symbol,
            chunk_kind=chunk_kind,
        )
        for chunk in new_chunks:
            chunk["project_id"] = project_id
            chunk["id"] = f"{project_id}_{chunk['id']}"
        chunk_records.extend(new_chunks)
        chunk_index += len(new_chunks)

    print(
        f"[PINECONE][CHUNK_BUILD] file={file_path} "
        f"segments={len(segments)} chunks={len(chunk_records)} anchors={len(anchors)}"
    )
    return chunk_records


def _extract_hit_score(hit: Dict[str, Any]) -> float:
    for key in ("_score", "score", "rerank_score"):
        value = hit.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return 0.0


def _search_records(user_id: str, search_text: str, top_k: int, filter_query: Dict[str, Any]) -> List[Dict[str, Any]]:
    results = file_index.search(
        namespace=user_id,
        query={
            "top_k": top_k,
            "inputs": {"text": search_text},
            "filter": filter_query,
        },
    )
    return results.get("result", {}).get("hits", [])

def vec_upsert_file_metadata(
    project_id: str,
    user_id: str,
    metadata_list: List[FileMetadata],
    file_contents: Optional[Dict[str, str]] = None,
) -> bool:
    """:Description:
        Upsert a list of file metadata into PineconeIndex, storing information on file path, features, purpose, keywords.
        Use user_id as namespace to ensure data isolation between users. 
    :Args:
    metadata_list -> List of metadata of each file created or updated
    :Return:
        Returns boolean value based on if upsert was successful or not. 
    """
    # We intentionally store file and chunk records separately so retrieval can
    # rank both coarse file intent and precise code snippets.
    records: list[dict[str, Any]] = []

    try:
        file_paths = [metadata["file_path"] for metadata in metadata_list]
        print(
            f"[PINECONE][UPSERT] Starting upsert project_id={project_id} "
            f"namespace={user_id} files={len(file_paths)} with_content={len(file_contents or {})}"
        )
        if file_paths:
            try:
                file_index.delete(
                    namespace=user_id,
                    filter={
                        "project_id": project_id,
                        "file_path": {"$in": file_paths},
                    },
                )
                print(
                    f"[PINECONE][UPSERT] Cleared stale records for {len(file_paths)} files "
                    f"in project {project_id}"
                )
            except Exception as delete_error:
                print(f"[WARN] Failed to clear stale file/chunk records before upsert: {delete_error}")

        file_record_count = 0
        chunk_record_count = 0
        for metadata in metadata_list:
            record = _build_file_record(project_id, metadata)
            records.append(record)
            file_record_count += 1

            content = (file_contents or {}).get(metadata["file_path"])
            if content:
                chunk_records = _build_chunk_records(project_id, metadata, content)
                records.extend(chunk_records)
                chunk_record_count += len(chunk_records)

        print(
            f"[PINECONE][UPSERT] Prepared records file_records={file_record_count} "
            f"chunk_records={chunk_record_count} total={len(records)}"
        )

        file_index.upsert_records(
            user_id, #User id as namespace
            records,
        )
        print(
            f"[PINECONE][UPSERT] Completed upsert project_id={project_id} "
            f"namespace={user_id} total_records={len(records)}"
        )
    
    except Exception as e:
        print(f"[ERROR] Failed to upsert file vectors: {e}")
        return False
    return True

def vec_delete_file_metadata(user_id: str, ids: list[str]) -> bool:
    try:
        file_index.delete(ids=ids, namespace=user_id)
        return True
    except Exception as e:
        print(f"[ERROR] Failed to delete file metadata: {e}")
        return False

def vec_search_file_metadata(user_id: str, project_id: str, search_text: str, top_k: int) -> list[dict[str, Any]]:
    """:Description:
        Search the file index with user_id as the namespace. Search text argument should ideally be 
        something related to the file purpose or file features. 

    :Args:
        search_query -> Text used to search the vector db for semantically similar records
        top_k -> Chooses the top k amount that are semantically closest to the query

    :Returns:
        Returns list of vectors and their relevant information stored
    """
    print(
        f"[PINECONE][SEARCH] Starting merged search project_id={project_id} "
        f"namespace={user_id} top_k={top_k} query={search_text!r}"
    )
    file_hits = _search_records(
        user_id=user_id,
        search_text=search_text,
        top_k=max(top_k * 2, 10),
        filter_query={"project_id": project_id, "record_type": "file"},
    )
    chunk_hits = _search_records(
        user_id=user_id,
        search_text=search_text,
        top_k=max(top_k * 3, 15),
        filter_query={"project_id": project_id, "record_type": "chunk"},
    )
    print(
        f"[PINECONE][SEARCH] Raw hits file_hits={len(file_hits)} "
        f"chunk_hits={len(chunk_hits)}"
    )

    file_score_by_path = {
        hit["fields"]["file_path"]: _extract_hit_score(hit)
        for hit in file_hits
        if hit.get("fields", {}).get("file_path")
    }

    merged_results: List[dict[str, Any]] = []
    seen: set[str] = set()

    for hit in chunk_hits:
        fields = hit.get("fields", {})
        file_path = fields.get("file_path")
        score = _extract_hit_score(hit)
        final_score = score + (file_score_by_path.get(file_path, 0.0) * 0.2)
        key = f"chunk:{file_path}:{fields.get('start_line')}:{fields.get('end_line')}"
        if key in seen:
            continue
        seen.add(key)
        merged_results.append(
            {
                "record_type": "chunk",
                "score": final_score,
                "file_path": file_path,
                "purpose": fields.get("purpose", ""),
                "features": fields.get("features", []),
                "keywords": fields.get("keywords", []),
                "defined_symbols": fields.get("defined_symbols", []),
                "dependencies": fields.get("dependencies", []),
                "content": fields.get("content", ""),
                "chunk_kind": fields.get("chunk_kind", ""),
                "chunk_index": fields.get("chunk_index", 0),
                "start_line": fields.get("start_line"),
                "end_line": fields.get("end_line"),
                "symbol": fields.get("symbol"),
            }
        )

    for hit in file_hits:
        fields = hit.get("fields", {})
        file_path = fields.get("file_path")
        key = f"file:{file_path}"
        if key in seen:
            continue
        seen.add(key)
        merged_results.append(
            {
                "record_type": "file",
                "score": _extract_hit_score(hit),
                "file_path": file_path,
                "purpose": fields.get("purpose", ""),
                "features": fields.get("features", []),
                "keywords": fields.get("keywords", []),
                "defined_symbols": fields.get("defined_symbols", []),
                "dependencies": fields.get("dependencies", []),
            }
        )

    merged_results.sort(key=lambda item: item.get("score", 0.0), reverse=True)
    final_results = merged_results[:top_k]

    for index, item in enumerate(final_results, 1):
        if item["record_type"] == "chunk":
            print(
                f"[PINECONE][SEARCH][RESULT {index}] type=chunk file={item['file_path']} "
                f"symbol={item.get('symbol')} lines={item.get('start_line')}-{item.get('end_line')} "
                f"score={item.get('score', 0.0):.4f}"
            )
        else:
            print(
                f"[PINECONE][SEARCH][RESULT {index}] type=file file={item['file_path']} "
                f"score={item.get('score', 0.0):.4f}"
            )

    return final_results

def vec_search_by_dependency(user_id: str, project_id: str, file_path: str) -> list:
    """
    :Description:
        Find all files that have the input argument file_path in their dependencies array.
        
    """
    results = file_index.search(
        namespace=user_id,
        query={
            "top_k": 20,
            "inputs": {"text": file_path},
            "filter": {
                "project_id": project_id,
                "dependencies": {"$in": [file_path]}
            }
        }
    )
    return [v["fields"] for v in results["result"]["hits"]]

def vec_fetch_records(user_id: str, project_id: str, file_paths: List[str]) -> list:
    """
    Fetch vector records for the given file paths by exact file_path match.
    Used to retrieve a file's own metadata including its dependencies array.
    """
    records = []
    for file_path in file_paths:
        results = file_index.search(
            namespace=user_id,
            query={
                "top_k": 1,
                "inputs": {"text": file_path},
                "filter": {
                    "project_id": project_id,
                    "file_path": {"$eq": file_path}
                }
            }
        )
        hits = results["result"]["hits"]
        if hits:
            records.append(hits[0]["fields"])
    return records
