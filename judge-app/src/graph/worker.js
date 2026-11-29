import importGraph from './importGraph';
import readOverview from './overview';
import { readGroup, readAccount, readPair } from './queries';
import createPractice from '../review/practice';

let graph;
let practice;
self.onmessage = async ({ data }) => {
  try {
    let result;
    if (data.op === 'init') {
      graph = await importGraph((label, progress) => self.postMessage({ progress, label }));
      practice = createPractice(graph.db);
      result = readOverview(graph.db);
    } else if (data.op === 'overview' && graph) result = readOverview(graph.db);
    else if (data.op === 'group' && graph) result = readGroup(graph.db, data.args.id);
    else if (data.op === 'account' && graph) result = readAccount(graph.db, data.args.id);
    else if (data.op === 'pair' && graph) result = readPair(graph.db, data.args.id, data.args.peer);
    else if (data.op === 'review' && practice) result = practice.plan(data.args);
    else if (data.op === 'approve' && practice) result = practice.approve(data.args);
    else if (data.op === 'simulate' && practice) result = practice.simulate(data.args);
    else throw new Error('This graph action is unavailable.');
    self.postMessage({ id: data.id, result });
  } catch (error) { self.postMessage({ id: data.id, error: error.message }); }
};
