---
title: AI chat helper
kicker: Help
lead: One block of text you paste at the start of a chat with any AI assistant. It tells the assistant how our setup works, so it can walk you through running a sheet of fires, one command at a time, and read what CCR prints back.
---

## How to use it

1. **Copy the skill.** Press **Copy the skill** below (or select the whole block and copy it).
2. **Start a new chat** with your assistant (Claude, ChatGPT, Gemini, or any other) and paste it as your first message.
3. **Underneath, say what you have and what you want.** For example:
   - *"I have a sheet of fires on my laptop. Help me run it."*
   - *"My sheet is in the batch folder myfires. What next?"*
   - the output of `wrf-batch plan …`, and *"Seven fires are blocked. What do I change in the sheet?"*
   - the output of `wrf-batch status myfires`, and *"Why did CRANSTON_2018 fail?"*
4. **Follow it step by step.** The assistant gives you commands to paste into your CCR terminal. Paste them, then paste what CCR prints back into the chat. It reads the output and tells you the next step.

## Good to know

- **It works one step at a time.** Run only the block it just gave you, and paste back all of the output, including errors.
- **It asks before spending.** Before any `submit` it states how many fires and the estimated core-hours, and waits for your yes. It starts with two or three fires.
- **It never deletes.** It will not give you a command that removes or overwrites anything in the shared folder.
- **It asks you for facts.** Where your sheet is, what to call the batch and how much you may spend come from you. It will not make up a fire's coordinates or times.
- **If it goes off track** (a hand-written `sbatch`, an edit inside a batch folder, "just delete it"), say "follow the skill's rules" or start a new chat and paste the skill again.
- **The first time** it will ask for your name and email, to set up your profile; the cluster then emails you when your simulations end.

Got an error message? There is a shorter helper just for those: [AI helper for error messages](skill-errors.html).

## The skill

<div class="copybar" markdown="0"><button type="button" onclick="(function(b){var t=document.querySelector('#skill-src code').textContent;function ok(){b.textContent='Copied';setTimeout(function(){b.textContent='Copy the skill'},2000)}if(navigator.clipboard){navigator.clipboard.writeText(t).then(ok,function(){fb()})}else fb();function fb(){var a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();try{document.execCommand('copy');ok()}catch(e){}document.body.removeChild(a)}})(this)">Copy the skill</button></div>

<div id="skill-src" markdown="1">

{{include:tools/wrfgate/SKILL.md}}

</div>
