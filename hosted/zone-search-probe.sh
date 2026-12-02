#!/usr/bin/env bash
# Which of the Librarian's search services a restricted zone reaches through its proxy.
# The URLs are the ones proxy/egress.py builds from config/egress.toml, with a
# neutral query. curl takes the proxy from https_proxy, as the egress gateway's urllib does.
#
#   bash zone-search-probe.sh [archive identifier]
#
# One line per URL: HTTP status, content type, bytes, seconds, host.
#   200 with JSON, XML or PDF and a real size   reachable
#   403, 407, or text/html from an API          the proxy blocked it, or answered with its own page
#   429 from api.semanticscholar.org            its limit without a key: reachable
#   406 from export.arxiv.org                   arXiv's own refusal, seen outside the zone too: run again later
# The Internet Archive serves a download from a host under archive.org (dn….ca.archive.org); -L follows it, so a 200
# on the last line means the proxy lets those hosts through too. The item is the first that the advancedsearch line
# finds, unless one is given as the argument.
set -u
[ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ] && { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0; }
q='Fermat+little+theorem'
search='https://archive.org/advancedsearch.php?q=title%3A%28disquisitiones%29&fl%5B%5D=identifier&rows=2&output=json'
echo "https_proxy=${https_proxy:-${HTTPS_PROXY:-(none)}}"
id="${1:-$(curl -sS -L --max-time 60 -A stevin-probe "$search" | grep -o '"identifier":"[^"]*"' | head -1 | cut -d'"' -f4)}"
echo "archive item: ${id:-(none found: the search failed)}"
for u in \
  "https://export.arxiv.org/api/query?search_query=all:$q&max_results=2&sortBy=relevance" \
  "https://arxiv.org/pdf/1501.00001" \
  "https://api.zbmath.org/v1/document/_search?search_string=$q&results_per_page=2" \
  "https://api.semanticscholar.org/graph/v1/paper/search?query=$q&limit=2&fields=title,year" \
  "https://api.crossref.org/works?query.bibliographic=$q&rows=2&select=DOI,title" \
  "$search" \
  "https://archive.org/metadata/$id" \
  "https://archive.org/download/$id/${id}_djvu.xml"
do
  host="$(echo "$u" | cut -d/ -f3)"
  curl -sS -L -o /dev/null --max-time 60 -A "stevin-probe" \
       -w "%{http_code}  %{content_type}  %{size_download} B  %{time_total} s  $host\n" "$u" \
    || echo "FAIL  $host"
  case "$host" in *arxiv.org) sleep 3 ;; esac      # arXiv asks for one request every three seconds
done
