---
title: AI helper for error messages
kicker: Help
lead: A second, shorter block of text for when something has gone wrong. Paste it into any AI chat together with the message you got, and it tells you what the message means and what to type next.
---

## How to use it

1. Press **Copy the error helper** below.
2. Start a new chat with your assistant (Claude, ChatGPT, Gemini, or any other) and paste it.
3. Underneath, paste the message you got, or the output of `wrf-batch status myfires`.
4. Do what it says, one command at a time, and paste back what CCR prints.

It covers every message the tool can print: mistakes in a command, why the plan blocked a fire, why a fire failed, the emails from the cluster, and the lines of `wrf-batch check`. It only ever gives commands that read things or `wrf-batch` commands, never ones that delete.

For being walked through a whole batch from the start, use the [AI chat helper](skill.html) instead.

## The error helper

<div class="copybar" markdown="0"><button type="button" onclick="(function(b){var t=document.querySelector('#skill-src code').textContent;function ok(){b.textContent='Copied';setTimeout(function(){b.textContent='Copy the error helper'},2000)}if(navigator.clipboard){navigator.clipboard.writeText(t).then(ok,function(){fb()})}else fb();function fb(){var a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();try{document.execCommand('copy');ok()}catch(e){}document.body.removeChild(a)}})(this)">Copy the error helper</button></div>

<div id="skill-src" markdown="1">

{{include:tools/wrfgate/SKILL_errors.md}}

</div>
