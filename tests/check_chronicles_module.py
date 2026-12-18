"""Run shared cases against the module parser without linking a worldserver.

Pass the module checkout path. Stub only the world data lookups, so fixture
IDs can be checked for shape and uniqueness independently of live realm data.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).resolve() / 'src'
cpp = (src / 'Chronicles.cpp').read_text()
parser = cpp[cpp.index('bool parseCsvIds('):cpp.index('Id opposingCapitalPair(')]
cases = json.loads(Path(__file__).with_name('chronicles-selectors.json').read_text())
driver = """
#include "Rules.h"
#include <charconv>
#include <optional>
#include <string_view>
#include <cassert>
using namespace Chronicles;
struct Fixture {
  bool LookupEntry(Id id) { return id != 0; }
  bool GetItemTemplate(Id id) { return id != 0; }
  bool GetCreatureTemplate(Id id) { return id != 0; }
  bool GetGameObjectTemplate(Id id) { return id != 0; }
} sAreaTableStore;
auto sObjectMgr = &sAreaTableStore;
""" + parser + "int main() {\n"
for kind, goal, encoded, valid in cases:
    enum = kind.title().replace('_','')
    driver += f'assert(bool(readPvpFilter(Kind::{enum}, {json.dumps(encoded)}, {goal})) == {json.dumps(valid)});\n'
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'selectors'
    subprocess.run(['g++','-std=c++20','-Wall','-Wextra','-Werror','-I',str(src),'-x','c++','-','-o',exe],
                   text=True,input=driver+'}\n',check=True)
    subprocess.run([exe],check=True)
print(len(cases), 'module selector cases passed')
