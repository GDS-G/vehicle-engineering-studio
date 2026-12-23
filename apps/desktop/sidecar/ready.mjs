/**
 * Finds the API address in one line of its log. On Windows the line can contain colour codes around
 * the address, because Python treats the null device used for stdout as a terminal.
 * @param {string} line
 * @returns {string | undefined}
 */
export const apiUrl = (line) => /http:\/\/127\.0\.0\.1:\d+/.exec(line)?.[0];
