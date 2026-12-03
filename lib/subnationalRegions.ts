/**
 * Curated subnational targets used by country configuration UI. Countries without an explicit
 * list receive a national-only fallback, so callers always have at least one valid scope.
 */
export interface SubnationalRegion { id:string; name:string; type:string; }

const configuredRegions:Record<string,SubnationalRegion[]>={
  chn:[
    {id:"national",name:"National sources",type:"National"},
    {id:"guangdong",name:"Guangdong",type:"Province"},
    {id:"shanghai",name:"Shanghai",type:"Municipality"},
    {id:"jiangsu",name:"Jiangsu",type:"Province"},
    {id:"china-hk",name:"China HK",type:"Special administrative region"},
    {id:"china-macao",name:"China Macao",type:"Special administrative region"},
    {id:"china-taiwan",name:"China Taiwan",type:"Region"},
  ],
  jpn:[{id:"national",name:"National sources",type:"National"},{id:"hokkaido",name:"Hokkaido",type:"Prefecture"},{id:"tokyo",name:"Tokyo",type:"Prefecture"},{id:"osaka",name:"Osaka",type:"Prefecture"},{id:"aichi",name:"Aichi",type:"Prefecture"}],
  usa:[{id:"national",name:"National sources",type:"National"},{id:"california",name:"California",type:"State"},{id:"texas",name:"Texas",type:"State"},{id:"new-york",name:"New York",type:"State"},{id:"washington",name:"Washington",type:"State"}],
  sgp:[{id:"national",name:"National sources",type:"National"},{id:"central",name:"Central Region",type:"Planning region"},{id:"east",name:"East Region",type:"Planning region"},{id:"west",name:"West Region",type:"Planning region"}],
  deu:[{id:"national",name:"National sources",type:"National"},{id:"bavaria",name:"Bavaria",type:"State"},{id:"nrw",name:"North Rhine-Westphalia",type:"State"},{id:"baden",name:"Baden-Württemberg",type:"State"}],
  bra:[{id:"national",name:"National sources",type:"National"},{id:"sao-paulo",name:"São Paulo",type:"State"},{id:"minas-gerais",name:"Minas Gerais",type:"State"},{id:"rio",name:"Rio de Janeiro",type:"State"}],
};

export function getSubnationalRegions(countryId:string):SubnationalRegion[]{
  return configuredRegions[countryId]||[{id:"national",name:"National sources",type:"National"}];
}

export function hasSubnationalCoverage(countryId:string){return (configuredRegions[countryId]?.length||0)>1;}
