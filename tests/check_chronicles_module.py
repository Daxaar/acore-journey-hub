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
#include <unordered_set>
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
  {instanceKey(36, 0, 0), {36, 0, 0, 5, {{161, 0, 0, 0, 19, "Rhahk'zor"}, {167, 6000, 6, 1, 20, "Edwin VanCleef"}}}},
  {instanceKey(189, 0, 165), {189, 0, 165, 5, {{446, 2000, 2, 0, 34, "Houndmaster Loksey"}, {447, 3000, 3, 1, 35, "Arcanist Doan"}}}},
  {instanceKey(631, 0, 0), {631, 0, 0, 10, {{856, 11000, 11, 1, 83, "The Lich King"}}}}
};
// Custom max level (mode 0)
auto fAll = readInstanceClearFilter("36,0,0,1,1,1,0,22,0,0", 1, &icat);
assert(fAll && fAll->requiredMask == ((Id(1) << 0) | (Id(1) << 6)) && fAll->minLevel == 0 && fAll->maxLevel == 22);
// Custom min/max range (mode 0)
auto fRange = readInstanceClearFilter("36,0,0,0,2,17,18,22,0,0;167", 2, &icat);
assert(fRange && fRange->requiredMask == (Id(1) << 6) && fRange->minLevel == 18 && fRange->maxLevel == 22);
// Within +-2 of highest required boss (full clear -> VanCleef lvl 20 -> 18..22)
auto fWithin = readInstanceClearFilter("36,0,0,1,1,1,0,0,1,2", 1, &icat);
assert(fWithin && fWithin->minLevel == 18 && fWithin->maxLevel == 22);
// Within +-0 of early selected boss only (Rhahk'zor lvl 19 -> exact 19..19)
auto fExactEarly = readInstanceClearFilter("36,0,0,1,1,0,0,0,1,0;161", 1, &icat);
assert(fExactEarly && fExactEarly->minLevel == 19 && fExactEarly->maxLevel == 19);
// No higher than boss + 2 (Arcanist Doan lvl 35 -> <= 37)
auto fCapPlus = readInstanceClearFilter("189,0,165,0,2,0,0,0,2,2;447", 1, &icat);
assert(fCapPlus && fCapPlus->minLevel == 0 && fCapPlus->maxLevel == 37);
// No higher than boss - 2 underleveled (VanCleef lvl 20 -> <= 18)
auto fUnder = readInstanceClearFilter("36,0,0,0,2,0,0,0,3,2", 1, &icat);
assert(fUnder && fUnder->minLevel == 0 && fUnder->maxLevel == 18);
// Skull raid boss (Lich King lvl 83): within +-2 impossible (min 81 > 80), within +-3 -> 80..80, underleveled -5 -> <= 78
assert(!bool(readInstanceClearFilter("631,0,0,0,10,0,0,0,1,2", 1, &icat)));
auto fLk3 = readInstanceClearFilter("631,0,0,0,10,0,0,0,1,3", 1, &icat);
assert(fLk3 && fLk3->minLevel == 80 && fLk3->maxLevel == 80);
auto fLkUnder = readInstanceClearFilter("631,0,0,0,10,0,0,0,3,5", 1, &icat);
assert(fLkUnder && fLkUnder->minLevel == 0 && fLkUnder->maxLevel == 78);
// Invalid shapes and bounds
assert(!bool(readInstanceClearFilter("36,0,0,0,6,0,0,0,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,2,1,0,0,0,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,512,0,0,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0,81,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,25,20,0,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,18,22,1,2", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0,0,3,0", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0,0,3,20", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0,0,0,0;999", 1, &icat)));
assert(!bool(readInstanceClearFilter("36,0,0,0,1,0,0,0,0,0;167,167", 1, &icat)));
assert(!bool(readInstanceClearFilter("999,0,0,0,1,0,0,0,0,0", 1, &icat)));
std::map<Id, Kind> metaKinds{{1, Kind::Fish}, {2, Kind::InstanceClear}, {3, Kind::InstanceClear}, {9, Kind::Meta}};
auto mAll = readMetaFilter("2,3", 2, 0, &metaKinds);
assert(mAll && mAll->children == (std::set<Id>{2, 3}));
auto mAny = readMetaFilter("1,2,3", 2, 0, &metaKinds);
assert(mAny && mAny->children.size() == 3);
assert(!bool(readMetaFilter("2,3", 3, 0, &metaKinds)));       // goal > count
assert(!bool(readMetaFilter("2,2", 1, 0, &metaKinds)));       // duplicate
assert(!bool(readMetaFilter("2,9", 1, 0, &metaKinds)));       // nested meta rejected (depth-1)
assert(!bool(readMetaFilter("2,99", 1, 0, &metaKinds)));      // missing child
assert(!bool(readMetaFilter("2,3", 1, 2, &metaKinds)));       // self-reference
assert(!bool(readMetaFilter("2;3", 1, 0, &metaKinds)));       // semicolon disallowed
std::unordered_set<Key> craftedValid{craftedItemKey(202, 4384), craftedItemKey(333, 38912)};
auto cSingle = readCraftedItemFilter("202,4384", 10, &craftedValid);
assert(cSingle && cSingle->skill == 202 && cSingle->item == 4384);
auto cScroll = readCraftedItemFilter("333,38912", 5, &craftedValid);
assert(cScroll && cScroll->skill == 333 && cScroll->item == 38912);
auto cAny = readCraftedItemFilter("202,0", 50, &craftedValid);
assert(cAny && cAny->skill == 202 && cAny->item == 0);
assert(!bool(readCraftedItemFilter("202,6948", 1, &craftedValid)));  // not crafted by Engineering
assert(!bool(readCraftedItemFilter("333,4384", 1, &craftedValid)));  // wrong profession for item
assert(!bool(readCraftedItemFilter("186,0", 1, &craftedValid)));     // gathering rejected
assert(!bool(readCraftedItemFilter("202,4384;1", 1, &craftedValid))); // semicolon disallowed
assert(!bool(readCraftedItemFilter("202,4384", 0, &craftedValid)));  // goal=0 rejected
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'selectors'
    subprocess.run(['g++','-std=c++20','-Wall','-Wextra','-Werror','-I',str(src),'-x','c++','-','-o',exe],
                   text=True,input=driver+'}\n',check=True)
    subprocess.run([exe],check=True)
print(len(cases), 'module selector cases passed')
