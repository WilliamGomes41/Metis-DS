"""Immutable Python carriers for already verified source views."""

from copy import deepcopy

from src.console_error import ConsoleError


def fail(code):
    raise ConsoleError(code)


class FrozenDict(dict):
    def _immutable(self,*args,**kwargs):
        fail('source_views_carrier_immutable')
    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _immutable
    def __deepcopy__(self,memo):
        return {k:deepcopy(v,memo) for k,v in self.items()}


class FrozenList(list):
    def _immutable(self,*args,**kwargs):
        fail('source_views_carrier_immutable')
    __setitem__ = __delitem__ = append = extend = insert = pop = remove = clear = sort = reverse = __iadd__ = __imul__ = _immutable
    def __deepcopy__(self,memo):
        return [deepcopy(v,memo) for v in self]


def freeze(value, _memo=None):
    if isinstance(value,(FrozenDict,FrozenList)):
        return value
    if not isinstance(value,(dict,list,tuple)):
        return value
    memo = {} if _memo is None else _memo
    if id(value) in memo:
        return memo[id(value)]
    if isinstance(value,dict):
        result = FrozenDict({k:freeze(v,memo) for k,v in value.items()})
    elif isinstance(value,list):
        result = FrozenList(freeze(v,memo) for v in value)
    else:
        result = tuple(freeze(v,memo) for v in value)
    memo[id(value)] = result
    return result


class FrozenExtraction(FrozenList):
    """A frozen stored extraction that keeps the Docling record its readers expect."""
    def __init__(self,rows,record):
        list.__init__(self,rows)
        self._record=freeze(record)
    @property
    def extraction_record(self):
        return deepcopy(self._record)


def freeze_extraction(fragments):
    """Freeze one read source so every consumer can share it by identity."""
    if fragments is None or isinstance(fragments,FrozenList):
        return fragments
    rows=freeze(fragments)
    record=getattr(fragments,'extraction_record',None)
    return rows if record is None else FrozenExtraction(rows,record)


class SourceFragments(FrozenList):
    def __init__(self,root,name,*,blocks_from=None):
        self.root,self.name=root,name
        self.indices=tuple(root.payload['views'][name]['fragment_indices'])
        list.__init__(self,[root.raw[i] for i in self.indices])
        if blocks_from is None:
            self.blocks=FrozenList((freeze(public),freeze(source)) for public,source in root.payload['views'][name]['blocks'])
            self.block_index=FrozenDict({public['block_id']:(public,source) for public,source in self.blocks})
        else:
            self.blocks, self.block_index = blocks_from.blocks, blocks_from.block_index
        self.fragment_index=FrozenDict({row['fragment_id']:row for row in self})
    def __deepcopy__(self,memo):
        return self
    @property
    def extraction_record(self):
        return deepcopy(self.root.docling_record)
    def filtered(self,name):
        carrier = self.root.filters[(self.name,name)]
        if carrier is not None:
            return carrier
        fail('source_views_filter_incompatible')


def stored_blocks(fragments):
    return fragments.blocks if isinstance(fragments,SourceFragments) else None


def stored_index(fragments,*,include_headings=False):
    if not isinstance(fragments,SourceFragments):
        return None
    carrier=fragments if include_headings else fragments.filtered('content')
    return carrier.block_index
