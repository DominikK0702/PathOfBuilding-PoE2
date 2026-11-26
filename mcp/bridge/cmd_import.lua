-- Character import from PoE API JSON (GET /character/poe2/<name> -> .character).
return function(bridge)
	local dkjson = require("dkjson")

	local function knownClass(name)
		local tree = build.spec.tree
		return tree.classNameMap[name] or tree.ascendNameMap[name] or (tree.internalAscendNameMap and tree.internalAscendNameMap[name])
	end

	bridge.register("import_character_json", function(args)
		if type(args.json) ~= "string" then
			bridge.fail("ImportError", "json must be a string")
		end
		local char, _, err = dkjson.decode(args.json)
		if type(char) ~= "table" then
			bridge.fail("ImportError", "invalid character JSON: " .. tostring(err))
		end
		if type(char.character) == "table" then
			char = char.character
		end
		if type(char.class) ~= "string" or not knownClass(char.class) then
			bridge.fail("ImportError", "unknown character class: " .. tostring(char.class))
		end
		char.level = tonumber(char.level) or 1
		char.equipment = type(char.equipment) == "table" and char.equipment or {}
		char.skills = type(char.skills) == "table" and char.skills or {}
		char.jewels = type(char.jewels) == "table" and char.jewels or {}
		local passives = type(char.passives) == "table" and char.passives or {}
		for _, key in ipairs({ "hashes", "specialisations", "skill_overrides", "jewel_data", "quest_stats" }) do
			if type(passives[key]) ~= "table" then
				passives[key] = {}
			end
		end
		char.passives = passives

		-- keep_build: re-import into the loaded build (keeps config, notes, other loadouts), like the GUI.
		if not args.keep_build then
			newBuild()
		end
		local keptPenalty = args.keep_build and build.configTab.input.resistancePenalty or nil
		local importTab = build.importTab
		-- Fresh import: replace items, skills and jewels.
		importTab.controls.charImportItemsClearItems.state = true
		importTab.controls.charImportItemsClearSkills.state = true
		importTab.controls.charImportTreeClearJewels.state = true

		local ok, importErr = pcall(function()
			importTab:ImportItemsAndSkills(char)
			importTab:ImportPassiveTreeAndJewels(char)
		end)
		if not ok then
			bridge.fail("ImportError", "PoB could not import this character: " .. tostring(importErr))
		end
		-- PoB's importer always resets the act resistance penalty to Endgame (its act estimate is a
		-- string like "Act 2" but is compared as a number). The API has no act info, so keep the user's setting.
		if args.keep_build and keptPenalty ~= nil then
			local configTab = build.configTab
			configTab.input.resistancePenalty = keptPenalty
			local control = configTab.varControls and configTab.varControls.resistancePenalty
			if control and control.SelByValue then
				control:SelByValue(keptPenalty, "val")
			end
			configTab:BuildModList()
		end
		if not args.keep_build then
			build.buildName = type(char.name) == "string" and char.name or ""
		end
		build.buildFlag = true
		bridge.recalc()
		return bridge.commands.summary({})
	end)
end
