/* Keep inherited permissions visible but unavailable in Django's dual selector.
 * Team grants stay fixed on the chosen side and are never submitted as extras.
 */
'use strict';
{
    const lockedOptions = new Map();
    const originalInit = SelectBox.init;
    const originalRedisplay = SelectBox.redisplay;
    const originalMove = SelectBox.move;
    const originalMoveAll = SelectBox.move_all;

    SelectBox.init = function(id) {
        const box = document.getElementById(id);
        if (box.dataset.extraPermissions === 'true') {
            lockedOptions.set(id.replace(/_from$/, '_to'), new Set(
                Array.from(box.options).filter(option => option.dataset.teamGrant === 'true').map(option => option.value)
            ));
        }
        originalInit(id);
    };

    SelectBox.redisplay = function(id) {
        originalRedisplay(id);
        const locked = lockedOptions.get(id);
        if (locked) {
            for (const option of document.getElementById(id).options) {
                option.disabled = locked.has(option.value);
            }
        }
    };

    SelectBox.move = function(from, to) {
        if (lockedOptions.has(from)) {
            for (const option of document.getElementById(from).options) {
                if (option.disabled) option.selected = false;
            }
        }
        originalMove(from, to);
    };

    SelectBox.move_all = function(from, to) {
        if (!lockedOptions.has(from)) {
            originalMoveAll(from, to);
            return;
        }
        for (const option of document.getElementById(from).options) {
            if (!option.disabled && SelectBox.cache_contains(from, option.value)) {
                SelectBox.add_to_cache(to, {value: option.value, text: option.text, displayed: 1});
                SelectBox.delete_from_cache(from, option.value);
            }
        }
        SelectBox.redisplay(from);
        SelectBox.redisplay(to);
    };
}
