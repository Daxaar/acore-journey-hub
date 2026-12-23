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
recipe_parser = cpp[cpp.index('struct RecipeEntry'):cpp.index('bool eligible(')]
cases = json.loads(Path(__file__).with_name('chronicles-selectors.json').read_text())
driver = """
#include "Rules.h"
#include <charconv>
#include <optional>
#include <string_view>
#include <unordered_map>
#include <cassert>
using namespace Chronicles;
struct Fixture {
  bool LookupEntry(Id id) { return id != 0; }
  bool GetItemTemplate(Id id) { return id != 0; }
  bool GetCreatureTemplate(Id id) { return id != 0; }
  bool GetGameObjectTemplate(Id id) { return id != 0; }
} sAreaTableStore;
auto sObjectMgr = &sAreaTableStore;
""" + parser + "\n" + recipe_parser + "int main() {\n"
for kind, goal, encoded, valid in cases:
    enum = kind.title().replace('_','')
    driver += f'assert(bool(readPvpFilter(Kind::{enum}, {json.dumps(encoded)}, {goal})) == {json.dumps(valid)});\n'
driver += """
std::unordered_map<Id, RecipeEntry> cat{{3449,{171,2,"Shadow Oil"}},{6692,{197,256,"Robes"}},{6704,{165,258,"Murloc"}},{7001,{164,2,"One"}},{7002,{164,258,"Two"}}};
assert(bool(readRecipeFilter("164,2;7001,7002", 2, &cat)));
assert(bool(readRecipeFilter("164,2;7001,7002", 1, &cat)));
assert(!bool(readRecipeFilter("164,2;7001,7002", 3, &cat)));
assert(!bool(readRecipeFilter("164,2;7001,7001", 1, &cat)));
assert(!bool(readRecipeFilter("197,2;6692", 1, &cat)));
assert(!bool(readRecipeFilter("186,0", 1, &cat)));
assert(!bool(readRecipeFilter("164,14", 1, &cat)));
assert(bool(readRecipeFilter("165,2;6704", 1, &cat)));
std::unordered_map<Key, InstanceEntry> icat{
  {instanceKey(36, 0, 0), {36, 0, 0, 5, {{161, 0, 0, 0, "Rhahk'zor"}, {167, 6000, 6, 1, "Edwin VanCleef"}}}},
  {instanceKey(189, 0, 165), {189, 0, 165, 5, {{446, 2000, 2, 0, "Houndmaster Loksey"}, {447, 3000, 3, 1, "Arcanist Doan"}}}}
};
auto fAll = readInstanceClearFilter("36,0,0,1,1,1,22", 1, &icat);
assert(fAll && fAll->requiredMask == ((Id(1) << 0) | (Id(1) << 6)));
auto fOne = readInstanceClearFilter("36,0,0,0,2,17,22;167", 2, &icat);
assert(fOne && fOne->requiredMask == (Id(1) << 6));
assert(bool(readInstanceClearFilter("189,0,165,0,2,0,40;447", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,6,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,2,1,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,512,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,81", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0;999", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0;167,167", 1, &icat)));
assert(!bool(readInstanceClearFilter("999,0,0,0,1,0,0", 1, &icat)));
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'selectors'
    subprocess.run(['g++','-std=c++20','-Wall','-Wextra','-Werror','-I',str(src),'-x','c++','-','-o',exe],
                   text=True,input=driver+'}\n',check=True)
    subprocess.run([exe],check=True)
print(len(cases), 'module selector cases passed')
