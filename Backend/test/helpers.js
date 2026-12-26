/**
 * The database holds a new figure until the worker's checks have passed it (migration 022). Tests that are about what
 * the API does with checked figures connect as the checks do; `raw` is the same database as anybody else sees it.
 */
export const checked = (url) => url && `${url}${url.includes('?') ? '&' : '?'}options=-c%20esg.checks%3Dtest`;
