"""
Redis Lua scripts for bandwidth optimization.
These run server-side to avoid transferring large datasets.
"""

# Script to check which SIDs have changed checksums
CHECK_CHANGED_SIDS = """
local prim_hash = KEYS[1]  -- props:nfl:cs:prim
local alt_prefix = KEYS[2]  -- props:nfl:cs:alt:
local sids = cjson.decode(ARGV[1])
local new_checksums = cjson.decode(ARGV[2])

local changed = {}
for i, sid in ipairs(sids) do
    local old_prim = redis.call('HGET', prim_hash, sid)
    local old_alt = redis.call('GET', alt_prefix .. sid)
    
    local new_prim = new_checksums[sid]['prim']
    local new_alt = new_checksums[sid]['alt']
    
    if old_prim ~= new_prim or old_alt ~= new_alt then
        table.insert(changed, sid)
    end
end

return cjson.encode(changed)
"""

# Script to fetch only needed data for changed SIDs
FETCH_CHANGED_DATA = """
local rows_prim = KEYS[1]
local rows_alt_prefix = KEYS[2]
local sids = cjson.decode(ARGV[1])

local result = {}
for i, sid in ipairs(sids) do
    result[sid] = {
        prim = redis.call('HGET', rows_prim, sid),
        alt = redis.call('GET', rows_alt_prefix .. sid)
    }
end

return cjson.encode(result)
"""

# Script to get index data for deleted SIDs (server-side join)
GET_DELETE_INFO = """
local idx_eid = KEYS[1]
local idx_ent = KEYS[2]
local idx_mkt = KEYS[3]
local primary_current = KEYS[4]
local del_sids = cjson.decode(ARGV[1])

local result = {}
for i, sid in ipairs(del_sids) do
    local eid = redis.call('HGET', idx_eid, sid)
    local ent = redis.call('HGET', idx_ent, sid)
    local mkt = redis.call('HGET', idx_mkt, sid)
    
    local primary_key = eid .. '|' .. ent .. '|' .. mkt
    local is_primary = redis.call('HGET', primary_current, primary_key)
    
    result[sid] = {
        eid = eid,
        ent = ent,
        mkt = mkt,
        is_primary = (is_primary == sid)
    }
end

return cjson.encode(result)
"""

