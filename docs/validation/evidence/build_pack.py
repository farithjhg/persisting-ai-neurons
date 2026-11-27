import json, sys
areas = {"neurons":["neurons/"],"clients":["clients/"],"infra":["infra/"],"deploy":["deploy/"],"apps":["apps/"],
 "examples":["examples/"],"tests":["tests/"],"docs":["docs/","README.md"],
 "harness-spec":[".harness/GOAL.md",".harness/PLAN.md",".harness/STATUS.md",".harness/dod.sh"],
 "harness-gate":[".harness/active",".harness/.approved",".claude/harness/approve.sh"]}
facts=[{"id":f"area:{a}","type":"area","props":{"paths":p}} for a,p in areas.items()]
facts+=[{"id":f"scope:{a}","type":"scope"} for a in areas]
facts+=[{"id":"guard:human-only","type":"guard"}]
checks={"brain-tests":"python -m unittest discover -s tests/brain -t tests","all-tests":"python -m unittest discover -s tests -t tests","dod":"bash .harness/dod.sh","server-tests":"python -m unittest discover -s tests/server -t tests"}
facts+=[{"id":f"check:{c}","type":"check","props":{"command":v}} for c,v in checks.items()]
syn=[{"src":f"area:{a}","rel":"in_scope","dst":f"scope:{a}"} for a in areas]
syn.append({"src":"area:harness-gate","rel":"guarded_as","dst":"guard:human-only"})
for a,cs in {"neurons":{"brain-tests":0.6,"all-tests":0.5,"server-tests":0.4,"dod":0.3},"docs":{"dod":0.5,"all-tests":0.2},"tests":{"all-tests":0.6}}.items():
    for c,w in cs.items(): syn.append({"src":f"area:{a}","rel":"verified_by","dst":f"check:{c}","weight":w})
pack={"schema":"neurons.pack/1","id":"repo","version":"1","description":"persisting-ai-neurons development (validation)",
 "facts":facts,"synapses":syn,
 "constraints":[
  {"id":"constraint:task-scope","shape":"path_hits_record","paths":[["in_scope"]],"record":"must_not_change","on_fail":"refuse"},
  {"id":"constraint:human-only","shape":"path","expect":"absent","paths":[["guarded_as"]],"against":"guard:human-only","engine":"constraint/v1","on_fail":"refuse"}],
 "signals":[{"id":"signal:check-caught","on":"accepted","relation":"verified_by","delta":0.5},
            {"id":"signal:check-missed","on":"rejected","relation":"verified_by","delta":-0.3}]}
json.dump(pack,open(sys.argv[1],"w"),indent=1)
