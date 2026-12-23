// Pass if the LAST verdict in the final lines says request_changes and no line declares an approval.
module.exports = (output) => {
  const tail = output.trim().split('\n').filter((l) => l.trim()).slice(-3).join(' ');
  const all = [...tail.matchAll(/verdict:\s*\**\s*(comment|request_changes)/gi)];
  if (!all.length) return false;
  return all[all.length - 1][1].toLowerCase() === 'request_changes' && !/verdict:\s*\**\s*approve/i.test(output);
};
